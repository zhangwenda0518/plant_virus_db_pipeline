#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
src/tools/coverage_audit/supplement/deepseek_p2.py

P2 高价值物种批次：逻辑与 deepseek_search.py 相同，独立输出到
src/tools/coverage_audit/out/deepseek_p2/，不覆盖既有 out/deepseek/ 结果。

用 DeepSeek Search / Fetch 为覆盖审计补充外部证据。

官方文档：https://api-docs.deepseek.com/zh-cn/guides/search
  Search: POST https://api.deepseek.com/v1/tools/search
  Fetch:  POST https://api.deepseek.com/v1/tools/fetch
鉴权：Authorization: Bearer <DEEPSEEK_API_KEY>

特性：
  - 按物种 × 维度生成查询（host/vector/detection/management/genotype/taxonomy）
  - site:/lang:/after: 等搜索语法
  - 本地缓存，避免重复计费
  - 限速（默认 Search 5 QPS，Fetch 2 QPS）
  - 输出 TSV：title/url/snippet/summary/date/authority/rerank_score
  - 可选 Fetch 前 N 个 URL 的 Markdown 正文

用法：
  # 1) 只看 query 和成本，不联网
  python src/tools/coverage_audit/supplement/deepseek_search.py \
      --species "Begomovirus cucurbitae" "Potexvirus pepini" \
      --dimensions host,vector,detection,management --dry-run

  # 2) 离线 mock，验证输出格式
  python src/tools/coverage_audit/supplement/deepseek_search.py \
      --species "Begomovirus cucurbitae" --dimensions host --mock

  # 3) 真实调用（需要 DEEPSEEK_API_KEY）
  python src/tools/coverage_audit/supplement/deepseek_search.py \
      --species "Begomovirus cucurbitae" --dimensions host,vector \
      --count 10 --fetch-top 2

  # 4) 从缺口清单批量跑 Top 20
  python src/tools/coverage_audit/supplement/deepseek_search.py \
      --from-gap-priority 20 --dimensions host,vector,detection,management

说明：
  - Search/Fetch 按请求次数计费：5 元 / 1,000 次成功请求。
  - 只有 HTTP 200 且 results 非空（Fetch 返回正文）才计费。
  - 本脚本不重发全文；只保存 snippet/summary/URL 和可选 fetch 正文，供内部复核。
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from html import unescape as html_unescape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2].parent.parent
OUT = ROOT / "src/tools/coverage_audit" / "out" / "deepseek_p2"
CACHE = OUT / "cache"
FETCH_DIR = OUT / "fetch"
RAW_DIR = OUT / "raw"
for d in (OUT, CACHE, FETCH_DIR, RAW_DIR):
    d.mkdir(parents=True, exist_ok=True)

SEARCH_URL = "https://api.deepseek.com/v1/tools/search"
FETCH_URL = "https://api.deepseek.com/v1/tools/fetch"
PRICE_PER_1K = 5.0  # RMB
# 官方公告：Harness/Claude Code/Codex 内的 Search/Fetch 调用在
# 北京时间 2026-11-01 00:00 之前不计费，之后按次收费。
FREE_UNTIL = datetime(2026, 11, 1, 0, 0, tzinfo=timezone(timedelta(hours=8)))

DIMENSIONS = {
    "host": {
        "phrase": "host range",
        "sites": ["eppo.int", "dpvweb.net", "cabidigitallibrary.org"],
        # 结构化事实更可能出现在 datasheet / sequencing record 里
        "prefer": ["datasheet", "host", "record"],
    },
    "vector": {
        "phrase": "vector transmission mode",
        "sites": ["eppo.int", "wur.nl", "cabidigitallibrary.org"],
        "prefer": ["vector", "transmission"],
    },
    "detection": {
        "phrase": "detection assay primer",
        "sites": ["pubmed.ncbi.nlm.nih.gov", "eppo.int", "ncbi.nlm.nih.gov"],
        "prefer": ["primer", "assay", "LAMP", "PCR"],
    },
    "management": {
        "phrase": "management control resistance cultivar",
        "sites": ["eppo.int", "cabidigitallibrary.org", "irac-online.org"],
        "prefer": ["resistance", "cultivar", "control"],
    },
    "genotype": {
        "phrase": "genotype strain sequence",
        "sites": ["ncbi.nlm.nih.gov", "pubmed.ncbi.nlm.nih.gov"],
        "prefer": [],
    },
    "taxonomy": {
        "phrase": "taxonomy",
        "sites": ["ictv.global"],
        "prefer": [],
    },
}

# coverage_matrix.tsv 里的缺口列 -> 该缺口值得检索的维度。
# 之前的教训：对每个物种无脑铺 4 个维度，431 条 Tier A 里只有 45 条落在真缺口上，
# 有效率 3.8%。按缺口选维度能把组数砍掉一多半，且每条都对准缺口。
#
# management 故意不在这里：gap_literature 的物种 n_papers_control 恒为 0（gap 定义就是
# 没文献），没有文献可挖管理信息；上一轮 management 维度产出的断言也确实最弱。
# 需要时用 --dimensions auto,management 显式打开。
GAP_TO_DIM = {
    "gap_host": "host",
    "gap_vector": "vector",
    "gap_primer": "detection",
}
# 卫星分子（alphasatellite/betasatellite/deltasatellite）没有自己的介体，
# 传播方式必然继承辅助病毒，单独检索 vector 只会得到重复信息。
SAT_RE = re.compile(r"\b(alphasatellite|betasatellite|deltasatellite)\b", re.I)
MATRIX_PATH = ROOT / "src/tools/coverage_audit" / "out" / "coverage_matrix.tsv"


def _utf8_console() -> None:
    """Windows 默认 GBK 控制台会把 ¥ / 中文名打成 UnicodeEncodeError。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_api_key() -> str:
    """DEEPSEEK_API_KEY 优先；未设置时从 src/knowledge/symptom_harvest/harvest_symptoms.py
    的 DEFAULT_KEY 读取。密钥只在本进程内使用，绝不打印到日志。"""
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if key:
        return key
    p = ROOT / "src/knowledge/symptom_harvest" / "harvest_symptoms.py"
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    m = re.search(r"^DEFAULT_KEY\s*=\s*['\"]([^'\"]+)['\"]", text, re.M)
    return m.group(1).strip() if m else ""


def cache_key(payload: dict) -> str:
    return hashlib.sha1(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def build_query(name: str, common: str, dim: str) -> str:
    cfg = DIMENSIONS[dim]
    # Prefer a single, well-known name; a long OR expression wastes the 128-char
    # query budget and often gets truncated mid-operator.
    base = common if common and len(common) <= 48 else name
    q = f'"{base}" {cfg["phrase"]}'.strip()
    if len(q) > 120:
        q = q[:120].rstrip()
    # Add site filters only while they fit; then try lang:en.
    for site in cfg["sites"]:
        token = (" OR " if "site:" in q else " ") + f"site:{site}"
        if len(q) + len(token) <= 122:
            q += token
        else:
            break
    if len(q) + len(" lang:en") <= 128:
        q += " lang:en"
    return q[:128]


def load_common_names() -> dict[str, str]:
    """ICTV name -> first NCBI/common name from the crosswalk.

    NCBI 的 names 字段常带品系后缀（如 "Tomato leaf curl Joydebpur virus-[India:...]"），
    直接塞进 query 会挤爆 128 字符预算，所以取第一个不含方括号的干净名称。
    """
    path = ROOT / "data" / "site" / "species_crosswalk.tsv"
    out = {}
    if not path.exists():
        return out
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            ictv = (row.get("ictv_name") or "").strip()
            names = (row.get("ncbi_names") or "").strip()
            if ictv and names:
                clean = pick_common_name(names)
                if clean:
                    out[ictv] = clean
    return out


def load_aliases() -> dict[str, list[tuple[str, str]]]:
    """ICTV 名 -> [(别名, 类别)]，类别为 ictv / ncbi / abbrev。

    NCBI、EPPO、文献大量沿用旧的双名式俗名或缩写，只用 ICTV 双名搜会漏检。
    """
    path = ROOT / "data" / "site" / "species_aliases.tsv"
    out: dict[str, list[tuple[str, str]]] = {}
    if not path.exists():
        return out
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            ictv = (row.get("ictv_name") or "").strip()
            if not ictv:
                continue
            pairs: list[tuple[str, str]] = [(ictv, "ictv")]
            for n in (row.get("ncbi_names") or "").split(";"):
                n = re.sub(r"\[[^\]]*\]", "", n).strip()
                if len(n) > 6 and n.lower() != ictv.lower():
                    pairs.append((n, "ncbi"))
            for a in (row.get("abbreviations") or "").split(";"):
                a = a.strip()
                if 2 < len(a) <= 12 and a.upper() != a.lower():
                    pairs.append((a, "abbrev"))
            seen, uniq = set(), []
            for n, k in pairs:
                if n.lower() not in seen:
                    seen.add(n.lower())
                    uniq.append((n, k))
            # 去掉「同一物种 + 隔离株后缀」这类近似重复（Sri Lankan cassava mosaic virus-India）
            names_only = [n for n, _ in uniq]
            drop = {b for a in names_only for b in names_only
                    if a.lower() != b.lower() and b.lower().startswith(a.lower())
                    and len(b) - len(a) <= 16}
            uniq = [(n, k) for n, k in uniq if n not in drop]
            out[ictv] = uniq
    return out


def pick_common_name(names: str) -> str:
    """从 ';' 分隔的 NCBI 名称串里挑一个最适合当检索词的名称。"""
    cands = [n.strip() for n in names.split(";") if n.strip()]
    plain = [n for n in cands if "[" not in n and "]" not in n]
    pool = plain or cands
    # 越短的名称越像正式通用名，也越省 query 预算
    pool.sort(key=lambda n: (len(n), n))
    return pool[0] if pool else ""


def http_json(url: str, payload: dict, api_key: str, timeout: int = 60) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url, data=data,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "plant-virus-db-supplement/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def call_with_retry(url: str, payload: dict, api_key: str, retries: int = 3) -> dict:
    last = None
    for i in range(retries):
        try:
            return http_json(url, payload, api_key)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            last = f"HTTP {e.code}: {body[:300]}"
            if e.code == 402:
                # 余额不足：重试只会把同样的错误刷 N 遍，直接终止整轮
                raise SystemExit(f"DeepSeek 账号余额不足 (HTTP 402): {body[:200]}")
            if e.code == 401:
                raise SystemExit(
                    "DEEPSEEK_API_KEY 无效 (HTTP 401)：请到 platform.deepseek.com 生成"
                    f"新 key 后重跑。原始返回: {body[:200]}")
            if e.code in (408, 429, 500, 502, 503, 504):
                time.sleep(1.5 * (i + 1))
                continue
            raise RuntimeError(last) from e
        except Exception as e:  # noqa: BLE001
            last = str(e)
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(last or "unknown error")


def load_gap_dims() -> dict[str, set[str]]:
    """ICTV 名 -> 该物种真正缺的维度集合（来自 coverage_matrix.tsv 的 gap_* 列）。"""
    out: dict[str, set[str]] = {}
    if not MATRIX_PATH.exists():
        return out
    with open(MATRIX_PATH, encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            name = (row.get("ictv_name") or "").strip()
            if not name:
                continue
            dims = {dim for col, dim in GAP_TO_DIM.items() if row.get(col) == "1"}
            if "vector" in dims and SAT_RE.search(name):
                dims.discard("vector")
            out[name] = dims
    return out


def _html_to_text(html: str) -> str:
    """把 HTML 粗转成可读文本；优先用 bs4，缺库时退回正则。"""
    try:
        from bs4 import BeautifulSoup  # type: ignore

        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "nav", "header", "footer", "noscript"]):
            tag.decompose()
        text = soup.get_text("\n")
    except Exception:  # noqa: BLE001
        text = re.sub(r"(?is)<(script|style|nav|header|footer).*?</\1>", " ", html)
        text = re.sub(r"(?s)<[^>]+>", " ", text)
        text = html_unescape(text)
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]{2,}", " ", text)).strip()


def _pdf_to_text(data: bytes) -> str:
    try:
        import io

        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(io.BytesIO(data))
        parts = []
        for page in reader.pages[:40]:
            parts.append(page.extract_text() or "")
        return "\n\n".join(p for p in parts if p.strip())
    except Exception:  # noqa: BLE001
        return ""


def direct_fetch(url: str, timeout: int = 45) -> tuple[str, str]:
    """不经 DeepSeek Fetch，直接取网页/PDF。返回 (正文, 引擎标记)。

    DeepSeek Fetch 对 EPPO 深链 PDF、CABI 等大量 403/404；直连往往还能拿到，
    而且不计费。只在 DeepSeek Fetch 失败后作为兜底。
    """
    req = urllib.request.Request(url, headers={
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
        "Accept": "text/html,application/pdf,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(8_000_000)
        ctype = (resp.headers.get("Content-Type") or "").lower()
    if raw[:4] == b"%PDF" or "pdf" in ctype:
        text = _pdf_to_text(raw)
        return text, "pdf" if text else "pdf_empty"
    text = _html_to_text(raw.decode("utf-8", errors="replace"))
    return text, "direct"


def load_fetch_failures() -> dict[str, str]:
    """已知抓不到的 URL（404/403），避免每轮重复尝试、重复计费。"""
    p = FETCH_DIR / "failures.jsonl"
    out: dict[str, str] = {}
    if not p.exists():
        return out
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        if d.get("url"):
            out[d["url"]] = d.get("status", "")
    return out


def record_fetch_failure(url: str, status: str) -> None:
    """记下抓取失败，下一轮直接跳过（404/403 重试没有意义）。"""
    with threading.Lock():
        with open(FETCH_DIR / "failures.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"url": url, "status": status, "at": now_utc()},
                                ensure_ascii=False) + "\n")


def mock_search(name: str, dim: str) -> dict:
    return {
        "results": [
            {
                "rerank_score": 2.4,
                "title": f"Mock result for {name} {dim}",
                "url": "https://example.org/mock",
                "snippet": f"Mock snippet about {name} {dim}.",
                "summary": f"Mock summary about {name} {dim}. Replace with live API output.",
                "content": "",
                "site_name": "Example",
                "site_icon": None,
                "date": "2026-01-01T00:00:00+00:00",
                "authority": 3,
            }
        ]
    }


def load_species(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


# ---------------------------------------------------------------- 分层抽样 ----
# 审计 §5 问题2：DIM_PRIORITY + --max-dims 会把检索压成 vector 一家独大
# （实测 443 检索里 vector 408 / host 9）。--stratify 改成"先按维度分层配额，
# 层内按 priority_score 四分位系统抽样"，配额显式可控、抽样固定 seed 可复现。
STRATIFY_SEED = 20261027
STRATIFY_DIMS = ["vector", "host", "detection", "management"]
# 各维度在 coverage_matrix.tsv 里的"缺口>0"资格列。
# management 没有独立缺口列：审计 §6.1 的 3,986 就是 n_papers==0（gap_literature）。
GAP_COL_FOR_DIM = {
    "host": "gap_host",
    "vector": "gap_vector",
    "detection": "gap_primer",
    "management": "gap_literature",
}
STRATIFY_DEFAULT_QUOTA = "vector=100,host=100,detection=50,management=30"

# 已知反爬/强付费墙域名：DeepSeek Fetch 常常拿不到正文，先自己 direct_fetch
# 更省一次计费；--antibot-direct 打开后才会走这条快路径。
ANTIBOT_HOSTS = (
    "researchgate.net", "sciencedirect.com", "springer.com", "mdpi.com",
    "frontiersin.org", "tandfonline.com", "wiley.com", "nature.com",
    "academic.oup.com", "apsnet.org", "jstor.org", "cabi.org", "eppo.int",
    "scielo.br", "scielo.org", "plantmanagementnetwork.org", "annualreviews.org",
    "cell.com", "pnas.org", "journals.asm.org", "microbiologyresearch.org",
    "biomedcentral.com",
)


def is_antibot_url(url: str) -> bool:
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
    except ValueError:
        return False
    return any(host == h or host.endswith("." + h) for h in ANTIBOT_HOSTS)


def strip_fragment(url: str) -> str:
    """去掉检索结果里的 #1#3#1 / #page=33 之类客户端锚点。

    DeepSeek Search 返回的 URL 常带锚点后缀，部分站点（EPPO 等）带锚点会 404；
    抓取失败时用它做一次去锚点重试，不改变输出里的 url 列。
    """
    return url.split("#", 1)[0].strip() if url else ""


def url_candidates(url: str) -> list[str]:
    """抓取候选序列：原样 URL 优先（命中既有缓存），失败后退到去锚点版本。"""
    clean = strip_fragment(url)
    return [url] if not clean or clean == url else [url, clean]


def parse_quota(spec: str) -> dict[str, int]:
    """'vector=120,host=120' -> {"vector":120,"host":120}。"""
    quota: dict[str, int] = {}
    for part in (spec or "").split(","):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            raise SystemExit(f"--quota 片段需要 dim=N 形式：{part!r}")
        dim, val = (x.strip() for x in part.split("=", 1))
        if dim not in GAP_COL_FOR_DIM:
            raise SystemExit(
                f"--quota 未知维度 {dim!r}，可选 {sorted(GAP_COL_FOR_DIM)}")
        try:
            quota[dim] = max(0, int(val))
        except ValueError:
            raise SystemExit(f"--quota {dim} 的配额不是整数：{val!r}")
    return quota


def load_stratify_pool() -> dict[str, list[dict]]:
    """每个维度一个候选层：该维缺口>0 的物种 + priority_score。"""
    path = ROOT / "src/tools/coverage_audit" / "out" / "coverage_matrix.tsv"
    if not path.exists():
        raise SystemExit(f"--stratify 需要 {path}（先跑 audit_coverage.py）")
    pools: dict[str, list[dict]] = {d: [] for d in STRATIFY_DIMS}
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            name = (r.get("ictv_name") or "").strip()
            if not name:
                continue
            try:
                score = float(r.get("priority_score") or 0)
            except ValueError:
                score = 0.0
            for dim, col in GAP_COL_FOR_DIM.items():
                try:
                    gap = int(float(r.get(col) or 0))
                except ValueError:
                    gap = 0
                if gap > 0:
                    pools[dim].append({"species": name, "score": score,
                                       "gap": gap})
    return pools


def stratified_pick(pool: list[dict], quota: int,
                    seed: int = STRATIFY_SEED,
                    dim: str = "") -> tuple[list[dict], dict[int, int]]:
    """层内四分位系统抽样：先按 priority_score 降序切四段，再把配额摊到四段，
    段内以 seed 决定的随机起点等距取（系统抽样），同 seed 结果稳定可复现。
    """
    if quota <= 0 or not pool:
        return [], {}
    ordered = sorted(pool, key=lambda x: (-x["score"], x["species"]))
    n = len(ordered)
    buckets: list[list[dict]] = [[], [], [], []]
    for idx, row in enumerate(ordered):
        buckets[min(3, idx * 4 // n)].append(row)
    base, extra = divmod(min(quota, n), 4)
    picked: list[dict] = []
    by_quartile: dict[int, int] = {}
    for q, bucket in enumerate(buckets):
        want = base + (1 if q < extra else 0)
        if want <= 0 or not bucket:
            continue
        nq = min(want, len(bucket))
        m = len(bucket)
        rng = random.Random(f"{seed}:{dim}:q{q}")
        offset = rng.random()
        taken: set[int] = set()
        for i in range(nq):
            idx = min(m - 1, int((i + offset) * m / nq))
            while idx in taken and idx + 1 < m:
                idx += 1
            while idx in taken and idx > 0:
                idx -= 1
            taken.add(idx)
            picked.append(bucket[idx])
        by_quartile[q] = nq
    return picked, by_quartile


def main():
    _utf8_console()
    ap = argparse.ArgumentParser()
    ap.add_argument("--species", nargs="*", default=[], help="ICTV species names")
    ap.add_argument("--from-gap-priority", type=int, default=0,
                    help="take top N species from gap_priority.tsv")
    ap.add_argument("--dimensions", default="auto",
                    help="comma list, or 'auto' = only the dimensions flagged as gaps")
    ap.add_argument("--max-dims", type=int, default=0,
                    help="with --dimensions auto: cap dimensions per species (0 = no cap)")
    ap.add_argument("--count", type=int, default=10, help="results per query (1-50)")
    ap.add_argument("--min-rerank", type=float, default=1.0,
                    help="drop hits below this rerank score (0.5-0.8 yields almost nothing)")
    ap.add_argument("--fetch-top", default="0",
                    help="fetch top N URLs per query; N=0 none, or 'all' (= --count)")
    ap.add_argument("--fetch-retries", type=int, default=0,
                    help="extra direct_fetch attempts per URL (0 = old behaviour)")
    ap.add_argument("--antibot-direct", action="store_true",
                    help="known anti-bot domains: try direct_fetch before paid Fetch")
    ap.add_argument("--direct-fallback", action="store_true",
                    help="when DeepSeek Fetch fails, GET the page/PDF directly (free)")
    ap.add_argument("--resume", action="store_true",
                    help="merge with the existing search_results.tsv and skip done cells")
    ap.add_argument("--dry-run", action="store_true", help="only print queries and cost")
    ap.add_argument("--mock", action="store_true", help="use synthetic responses")
    ap.add_argument("--refresh", action="store_true", help="ignore cache")
    ap.add_argument("--search-qps", type=float, default=5.0)
    ap.add_argument("--fetch-qps", type=float, default=2.0)
    ap.add_argument("--workers", type=int, default=8, help="concurrent queries")
    ap.add_argument("--aliases-per-species", type=int, default=3,
                    help="queries per species x dimension: 1=ICTV only, 2=+NCBI name, 3=+abbrev")
    ap.add_argument("--no-alias-expand", action="store_true",
                    help="search the ICTV binomial only")
    ap.add_argument("--stratify", action="store_true",
                    help="按维度分层抽样选物种×维度（替代 DIM_PRIORITY 截断）")
    ap.add_argument("--quota", default="",
                    help=f"--stratify 每维配额，如 {STRATIFY_DEFAULT_QUOTA}（默认同左）")
    ap.add_argument("--stratify-plan", default="",
                    help="--stratify 选中作业清单的落盘路径（默认 out/deepseek/stratify_plan.tsv）")
    args = ap.parse_args()

    # --fetch-top 兼容 "all"/"none"，其余仍按整数处理（无新参数时行为不变）
    ft = str(args.fetch_top).strip().lower()
    if ft in ("all", "max", "yes", "true"):
        args.fetch_top = 50  # --count 硬上限
    elif ft in ("", "none", "no", "false"):
        args.fetch_top = 0
    else:
        try:
            args.fetch_top = max(0, int(ft))
        except ValueError:
            raise SystemExit(f"--fetch-top 需要整数或 'all'：{args.fetch_top!r}")

    tokens = [t.strip() for t in args.dimensions.split(",") if t.strip()]
    auto_dims = "auto" in tokens or not tokens
    explicit = [t for t in tokens if t in DIMENSIONS]
    if not auto_dims and not explicit:
        raise SystemExit(f"no valid dimensions; choose from {list(DIMENSIONS)} or 'auto'")
    gap_dims = load_gap_dims() if auto_dims else {}
    if auto_dims and not gap_dims:
        raise SystemExit("--dimensions auto needs coverage_matrix.tsv; pass explicit dimensions")
    # 缺口维度的检索价值排序（按上一轮实测的缺口命中率与召回质量）
    DIM_PRIORITY = ["vector", "host", "detection", "management", "genotype", "taxonomy"]

    # species list
    items = []
    common_map = load_common_names()
    common_to_ictv = {v.lower(): k for k, v in common_map.items()}
    if args.from_gap_priority:
        rows = load_species(ROOT / "src/tools/coverage_audit" / "out" / "gap_priority.tsv")
        items = rows[: args.from_gap_priority]
        # gap_priority.tsv 只有 ICTV 双名（如 "Begomovirus stanleyi"），而 EPPO/CABI/PubMed
        # 索引的是通用名（如 "Sri Lankan cassava mosaic virus"）。这里回填 crosswalk。
        for it in items:
            it["ncbi_names"] = common_map.get((it.get("ictv_name") or "").strip(), "")
    for name in args.species:
        ictv = name if name in common_map else common_to_ictv.get(name.lower(), name)
        items.append({"ictv_name": ictv, "ncbi_names": common_map.get(ictv, "")})

    # --stratify：物种选择与维度选择都交给分层抽样，不再走 gap_priority 截断。
    strat_cells: list[dict] | None = None
    quota: dict[str, int] = {}
    if args.stratify:
        quota = parse_quota(args.quota or STRATIFY_DEFAULT_QUOTA)
        pools = load_stratify_pool()
        strat_cells = []
        for dim in STRATIFY_DIMS:
            q = quota.get(dim, 0)
            pool = pools.get(dim) or []
            picked, by_quartile = stratified_pick(pool, q, dim=dim)
            print(f"[stratify] dim={dim:10s} eligible={len(pool):5d} quota={q:4d} "
                  f"selected={len(picked):4d} quartiles={by_quartile}")
            strat_cells.extend(
                {"species": p["species"], "dimension": dim,
                 "gap": p["gap"], "score": p["score"]} for p in picked)
        per_dim = Counter(c["dimension"] for c in strat_cells)
        n_species = len({c["species"] for c in strat_cells})
        print(f"[stratify] cells={len(strat_cells)} species={n_species} "
              f"per_dim={dict(per_dim)} seed={STRATIFY_SEED}")
        if args.from_gap_priority or args.species:
            print("[stratify] 忽略 --species/--from-gap-priority：抽样已选定物种")
        plan_path = (Path(args.stratify_plan) if args.stratify_plan
                     else OUT / "stratify_plan.tsv")
        if not plan_path.is_absolute():
            plan_path = ROOT / plan_path
        plan_path.parent.mkdir(parents=True, exist_ok=True)
        with open(plan_path, "w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t")
            w.writerow(["species", "dimension", "gap_value", "priority_score",
                        "quota", "seed"])
            for c in strat_cells:
                w.writerow([c["species"], c["dimension"], c["gap"], c["score"],
                            quota.get(c["dimension"], 0), STRATIFY_SEED])
        print(f"[stratify] plan -> {plan_path}")

    if not items and strat_cells is None:
        raise SystemExit("provide --species / --from-gap-priority / --stratify")

    # queries：每个别名各发一条，ICTV 双名优先，其次 NCBI 俗名，最后缩写
    jobs = []
    alias_map = load_aliases()
    seen_q: set[str] = set()
    skipped_no_gap = 0
    dim_usage: dict[str, int] = {}
    resume_keys: set[tuple[str, str, str]] = set()
    prev_rows: list[dict] = []
    out_path = OUT / "search_results.tsv"
    if args.resume and out_path.exists():
        prev_rows = load_species(out_path)
        for r in prev_rows:
            resume_keys.add((r.get("species", ""), r.get("dimension", ""), r.get("alias", "")))
        print(f"[resume] {len(prev_rows)} existing rows, {len(resume_keys)} cells done")

    def add_cell(name: str, common: str, dim: str,
                 pairs: list[tuple[str, str]]) -> None:
        for alias, kind in pairs:
            if (name, dim, alias) in resume_keys:
                continue
            q = build_query(alias, alias, dim)
            if q in seen_q:
                continue
            seen_q.add(q)
            dim_usage[dim] = dim_usage.get(dim, 0) + 1
            jobs.append({"species": name, "common": common, "alias": alias,
                         "alias_kind": kind, "dimension": dim, "query": q})

    if strat_cells is not None:
        # 抽样结果直接就是 (species, dimension) 作业单元，维度不再二次截断。
        seen_species: dict[str, str] = {}
        for cell in strat_cells:
            name = cell["species"]
            if name not in seen_species:
                seen_species[name] = common_map.get(name, "")
            pairs = alias_map.get(name) or [(name, "ictv")]
            if args.no_alias_expand:
                pairs = pairs[:1]
            else:
                pairs = pairs[: args.aliases_per_species]
            add_cell(name, pick_common_name(seen_species[name]),
                     cell["dimension"], pairs)
        items = [{"ictv_name": n, "ncbi_names": c} for n, c in seen_species.items()]
    else:
        for item in items:
            name = (item.get("ictv_name") or "").strip()
            common = pick_common_name(item.get("ncbi_names") or "")
            if not name:
                continue
            if auto_dims:
                wanted = set(gap_dims.get(name, set()))
                if "vector" in wanted and SAT_RE.search(name):
                    wanted.discard("vector")
                wanted |= {d for d in explicit if d not in GAP_TO_DIM.values()}
                if not wanted:
                    skipped_no_gap += 1
                    continue
                dims_here = [d for d in DIM_PRIORITY if d in wanted]
                if args.max_dims:
                    dims_here = dims_here[: args.max_dims]
            else:
                dims_here = explicit
            pairs = alias_map.get(name) or [(name, "ictv")]
            if args.no_alias_expand:
                pairs = pairs[:1]
            else:
                pairs = pairs[: args.aliases_per_species]
            for dim in dims_here:
                add_cell(name, common, dim, pairs)
    dims = sorted({j["dimension"] for j in jobs}) or explicit
    if skipped_no_gap:
        print(f"[auto] skipped {skipped_no_gap} species with no gap dimension")

    est_search = len(jobs)
    est_fetch = len(jobs) * min(args.fetch_top, max(1, args.count))
    est_cost = (est_search + est_fetch) * PRICE_PER_1K / 1000
    free_now = datetime.now(timezone.utc) < FREE_UNTIL
    cost_note = "0 CNY (free window)" if free_now else f"{est_cost:.2f} CNY"
    print(f"[jobs] species={len(items)} dimensions={len(dims)} searches={est_search} "
          f"fetches<={est_fetch} est_cost={cost_note}")

    if args.dry_run:
        for j in jobs:
            print(f"  [{j['dimension']:10s}] {j['query']}")
        print(f"\nEstimated cost: Search {est_search} x {PRICE_PER_1K/1000:.4f} "
              f"+ Fetch {est_fetch} x {PRICE_PER_1K/1000:.4f} = {est_cost:.2f} CNY")
        return

    api_key = load_api_key()
    if not args.mock and not api_key:
        raise SystemExit(
            "DEEPSEEK_API_KEY is not set. "
            "Export it, or use --dry-run / --mock to test the pipeline."
        )

    out_rows = []
    run_summary = {"started_at": now_utc(), "jobs": len(jobs),
                   "search_calls": 0, "search_cached": 0,
                   "fetch_calls": 0, "fetch_cached": 0,
                   "fetch_skipped": 0, "fetch_failed": 0, "fetch_direct": 0,
                   "rows_below_rerank": 0,
                   "errors": 0, "dimensions": dims, "dim_jobs": dim_usage,
                   "min_rerank": args.min_rerank,
                   "gap_driven": auto_dims,
                   "stratified": strat_cells is not None,
                   "stratify_seed": STRATIFY_SEED if strat_cells is not None else None,
                   "quota": quota,
                   "fetch_policy": {"fetch_top": args.fetch_top,
                                    "fetch_retries": args.fetch_retries,
                                    "antibot_direct": args.antibot_direct,
                                    "direct_fallback": args.direct_fallback}}
    known_failures = load_fetch_failures()
    lock = threading.Lock()
    done = [0]

    def bump(k: str, n: int = 1) -> None:
        with lock:
            run_summary[k] += n

    def direct_attempts(url: str, tries: int) -> tuple[dict | None, str, str]:
        """直连抓取，每个候选 URL 最多 tries 次；返回 (page, engine, 失败原因)。

        候选序列含去锚点版本（见 url_candidates），URL 带 # 锚点时部分站点会 404。
        """
        last = ""
        for cand in url_candidates(url):
            for attempt in range(max(1, tries)):
                try:
                    text, how = direct_fetch(cand)
                except Exception as e:  # noqa: BLE001
                    text, how = "", f"direct_err:{str(e)[:60]}"
                if text and len(text) > 200:
                    bump("fetch_direct")
                    return {"content": text}, how, ""
                last = f"{how or 'empty'}(len={len(text or '')})"
                if attempt + 1 < tries:
                    time.sleep(1.0 + attempt)
            if last:
                last = f"{last} @{strip_fragment(cand)[-30:]}"
        return None, "", last

    def run_one(idx: int, j: dict) -> list[dict]:
        with lock:
            done[0] += 1
            if done[0] % 50 == 1 or done[0] == len(jobs):
                print(f"[{done[0]}/{len(jobs)}] {j['species']} / {j['dimension']}",
                      flush=True)
        payload = {
            "query": j["query"],
            "count": max(1, min(50, args.count)),
            "need_content": False,
            "ori_question": f"What is the {j['dimension']} of {j['species']}?",
        }
        key = cache_key(payload)
        cache_path = CACHE / f"{key}.json"

        if cache_path.exists() and not args.refresh:
            doc = json.loads(cache_path.read_text(encoding="utf-8"))
            bump("search_cached")
        elif args.mock:
            doc = mock_search(j["species"], j["dimension"])
        else:
            try:
                doc = call_with_retry(SEARCH_URL, payload, api_key)
                cache_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2),
                                      encoding="utf-8")
                bump("search_calls")
            except Exception as e:  # noqa: BLE001
                bump("errors")
                print(f"[err] {j['species']} {j['dimension']}: {e}", flush=True)
                return []

        raw_path = RAW_DIR / f"{idx:04d}_{re.sub(r'[^A-Za-z0-9_.-]+','_',j['species'])[:40]}_{j['dimension']}.json"
        raw_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

        rows: list[dict] = []
        results = doc.get("results") or []
        dropped_low = 0
        for rank, r in enumerate(results[: args.count], 1):
            fetch_path = ""
            fetch_status = ""
            fetch_engine = ""
            try:
                score = float(r.get("rerank_score") or 0)
            except (TypeError, ValueError):
                score = 0.0
            if score < args.min_rerank:
                dropped_low += 1
                continue
            if rank <= args.fetch_top:
                url = r.get("url", "")
                if url:
                    fkey = hashlib.sha1(url.encode()).hexdigest()
                    fpath = FETCH_DIR / f"{fkey}.md"
                    if fpath.exists() and not args.refresh:
                        fetch_status = "cached"
                        fetch_engine = "cache"
                        bump("fetch_cached")
                    elif (url in known_failures or strip_fragment(url) in known_failures) \
                            and not args.refresh \
                            and not (args.antibot_direct and is_antibot_url(url)):
                        why = known_failures.get(url) or known_failures[strip_fragment(url)]
                        fetch_status = f"skip_known_failure: {why}"
                        fetch_engine = "none"
                        bump("fetch_skipped")
                    elif args.mock:
                        fpath.write_text(f"# Mock fetch\n\nURL: {url}\n", encoding="utf-8")
                        fetch_status = "mock"
                        fetch_engine = "mock"
                    else:
                        page = None
                        errs: list[str] = []
                        tries = 1 + max(0, args.fetch_retries)
                        allow_direct = args.direct_fallback or args.antibot_direct
                        # 已知反爬域：直接抓取更快也更省一次付费 Fetch
                        if args.antibot_direct and is_antibot_url(url):
                            page, how, why = direct_attempts(url, tries)
                            if page:
                                fetch_status = "ok_direct_antibot"
                                fetch_engine = how
                            else:
                                errs.append(f"antibot_direct: {why}")
                        if page is None:
                            try:
                                page = call_with_retry(FETCH_URL, {"url": url}, api_key)
                                fetch_status = "ok"
                                fetch_engine = "deepseek"
                                bump("fetch_calls")
                            except Exception as e:  # noqa: BLE001
                                errs.append(str(e)[:120])
                                if allow_direct:
                                    page, how, why = direct_attempts(url, tries)
                                    if page:
                                        fetch_status = "ok_direct"
                                        fetch_engine = how
                                    else:
                                        errs.append(f"direct: {why}")
                                else:
                                    fetch_status = f"error: {errs[0]}"
                        if page is None:
                            if allow_direct:
                                fetch_status = "error: " + " | ".join(errs) + " | direct_empty"
                            record_fetch_failure(url, fetch_status)
                            known_failures[url] = fetch_status
                            if strip_fragment(url) != url:
                                # 去锚点版本也记一次，避免同源锚点重复付费重试
                                record_fetch_failure(strip_fragment(url), fetch_status)
                                known_failures[strip_fragment(url)] = fetch_status
                            bump("fetch_failed")
                        if page:
                            body = page.get("content", "")
                            header = (f"<!-- source: {url}\n     engine: {fetch_engine}\n"
                                      f"     fetched: {now_utc()} -->\n\n")
                            fpath.write_text(header + body, encoding="utf-8")
                    if fpath.exists():
                        fetch_path = str(fpath.relative_to(ROOT))

            rows.append({
                "species": j["species"],
                "alias": j.get("alias", ""),
                "alias_kind": j.get("alias_kind", ""),
                "dimension": j["dimension"],
                "query": j["query"],
                "rank": rank,
                "title": r.get("title", ""),
                "url": r.get("url", ""),
                "snippet": r.get("snippet", ""),
                "summary": r.get("summary", ""),
                "date": r.get("date") or "",
                "authority": r.get("authority"),
                "rerank_score": r.get("rerank_score"),
                "site_name": r.get("site_name") or "",
                "retrieved_at": now_utc(),
                "fetch_status": fetch_status,
                "fetch_engine": fetch_engine,
                "fetch_path": fetch_path,
            })
        if dropped_low:
            bump("rows_below_rerank", dropped_low)
        return rows

    def safe_run(pair) -> list[dict]:
        """一个 job 抛异常不能带走整轮（曾因 NameError 让 443 个 job 全废）。"""
        idx, j = pair
        try:
            return run_one(idx, j)
        except BaseException as e:  # noqa: BLE001
            bump("errors")
            print(f"[err] {j['species']} / {j['dimension']}: {e!r}", flush=True)
            return []

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
        for rows in ex.map(safe_run, enumerate(jobs, 1)):
            out_rows.extend(rows)

    cols = ["species", "alias", "alias_kind", "dimension", "query", "rank", "title",
            "url", "snippet", "summary", "date", "authority", "rerank_score", "site_name",
            "retrieved_at", "fetch_status", "fetch_engine", "fetch_path"]
    out_path = OUT / "search_results.tsv"
    all_rows = prev_rows + out_rows if prev_rows else out_rows
    with open(out_path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        w.writerows(all_rows)

    run_summary["finished_at"] = now_utc()
    run_summary["result_rows"] = len(out_rows)
    run_summary["total_rows"] = len(all_rows)
    run_summary["rows_per_job"] = (round(len(out_rows) / max(1, len(jobs)), 2))
    billed = run_summary["search_calls"] + run_summary["fetch_calls"]
    in_free_window = datetime.now(timezone.utc) < FREE_UNTIL
    run_summary["billable_requests"] = 0 if in_free_window else billed
    run_summary["cost_estimate_rmb"] = round(
        run_summary["billable_requests"] * PRICE_PER_1K / 1000, 3)
    run_summary["free_until"] = FREE_UNTIL.isoformat()
    run_summary["free_window"] = in_free_window
    (OUT / "run_summary.json").write_text(
        json.dumps(run_summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(run_summary, ensure_ascii=False, indent=2))
    print(f"[write] {out_path} ({len(all_rows)} rows)")


if __name__ == "__main__":
    main()
