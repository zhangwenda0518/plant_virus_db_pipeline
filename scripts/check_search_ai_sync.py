#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_search_ai_sync.py — 首页检索 / AI 助手与内容层同步自检

2026-12 内容层新增了 /explore/ 十维探索、/virus/<slug>/ 静态实体页、
PVDCDB 病害、检疫状态与官方疫情。本脚本用低成本断言防止三类回归：

  1. 全局索引漏掉新实体（virus_pages/index.json 的 5,512 个名称/ICTV/别名）；
  2. 检索索引或 AI prompt 又把用户送到已退役的 /explorer/、/species/、/vector/；
  3. 首页检索 UI 缺少新类型（disease/outbreak/regulation）或 AI 示例。

用法：
    python scripts/check_search_ai_sync.py
    python scripts/check_search_ai_sync.py --json
退出码 0 = 通过；1 = 有失败项（可直接接 CI / pre-deploy）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IDX = ROOT / "data/site/global_search_index.json"
CORPUS = ROOT / "data/site/global_search_corpus.json"
VP = ROOT / "data/site/virus_pages/index.json"
HOME = ROOT / "src/web/site/index.html"
AI_JS = ROOT / "src/web/site/lib/ai-assistant.js"
def _first_existing(*paths):
    for p in paths:
        if p.exists():
            return p
    return paths[0]


_PRIMER_LOCAL = ROOT / "src/tools/virus_primer"
_PRIMER_REMOTE = Path("/opt/plant_virus_db/primer_design_server")
CHAT = _first_existing(_PRIMER_LOCAL / "step5_web_server_PROD.py",
                       _PRIMER_LOCAL / "step5_web_server.py",
                       _PRIMER_REMOTE / "step5_web_server.py")
CHAT_LIVE = _first_existing(_PRIMER_LOCAL / "step5_web_server.py",
                            _PRIMER_REMOTE / "step5_web_server.py")
AGENT = _first_existing(_PRIMER_LOCAL / "agent_api.py",
                        _PRIMER_REMOTE / "agent_api.py")

REQUIRED_MODULE_URLS = {
    "/explore/",
    "/explore/countries/",
    "/explore/time/",
    "/explore/hosts/",
    "/explore/genome/",
    "/explore/structure/",
    "/explore/symptoms/",
    "/explore/taxonomy/",
    "/explore/vectors/",
    "/explore/transmission/",
    "/explore/control/",
    "/task-center/",
    "/viruspage/",
    "/diseases/",
    "/alerts/",
    "/regulatory/",
    "/control/",
    "/sra/",
}


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args()

    fail, warn, ok = [], [], []

    def check(cond, msg):
        (ok if cond else fail).append(msg)

    # ---- 1. 索引与实体覆盖（核心 + 文献/基因分片）--------------------------
    doc = load_json(IDX)
    core = doc.get("records") or []
    corpus = load_json(CORPUS).get("records") or [] if CORPUS.exists() else []
    recs = core + corpus
    viruses = [r for r in core if r.get("t") == "virus"]
    counts = (doc.get("meta") or {}).get("counts") or {}
    ccounts = (doc.get("meta") or {}).get("corpus_counts") or {}
    check(len(recs) > 40000, f"index records = {len(recs):,} ({len(core):,} core + {len(corpus):,} corpus)")
    check(CORPUS.exists() and len(corpus) > 20000, f"corpus shard records = {len(corpus):,}")
    check((doc.get("meta") or {}).get("corpus_total") == len(corpus),
          "core meta advertises corpus_total for the homepage hint")
    check(counts.get("module", 0) >= 60, f"module records = {counts.get('module', 0)}")
    check(counts.get("disease", 0) >= 4000, f"disease records = {counts.get('disease', 0)}")
    check(counts.get("outbreak", 0) >= 300, f"outbreak records = {counts.get('outbreak', 0)}")
    check(counts.get("regulation", 0) >= 1500, f"regulation records = {counts.get('regulation', 0)}")
    check(ccounts.get("paper", 0) >= 5000, f"paper shard records = {ccounts.get('paper', 0)}")
    check(ccounts.get("gene", 0) >= 10000, f"gene shard records = {ccounts.get('gene', 0)}")
    with_slug = sum(1 for r in viruses if r.get("slug"))
    check(with_slug >= 5000, f"virus records with profile slug = {with_slug:,}")

    hay = set()
    for r in viruses:
        for x in [r.get("n"), *(r.get("a") or [])]:
            if x:
                hay.add(norm(x))
                # 2026-12-07: core labels can be "Name · alias"; the entity
                # list stores the bare name, so index each side separately.
                for _part in str(x).split("·"):
                    _part = _part.strip()
                    if _part:
                        hay.add(norm(_part))
    entities = (load_json(VP).get("entities") or [])
    missing = [e for e in entities
               if norm(e.get("n")) not in hay and norm(e.get("i")) not in hay]
    check(not missing, f"virus entities searchable: {len(entities) - len(missing)}/{len(entities)}")
    if missing:
        fail.append("missing entities: " + ", ".join(
            (e.get("i") or e.get("n") or e.get("s")) for e in missing[:8]))

    # ---- 2. 路由 -----------------------------------------------------------
    module_urls = {r.get("u") for r in recs if r.get("t") == "module"}
    missing_modules = sorted(REQUIRED_MODULE_URLS - module_urls)
    check(not missing_modules, f"required module routes = {len(REQUIRED_MODULE_URLS)}")
    if missing_modules:
        fail.append("missing module URLs: " + ", ".join(missing_modules))

    stale = []
    for r in recs:
        urls = [r.get("u") or ""]
        urls += list((r.get("x") or {}).values())
        for u in urls:
            u = str(u)
            # /relations/vector/ 是有效路由；只抓独立的 /vector/
            if ("/explorer/" in u
                    or ("/species/" in u and not u.startswith("/primers/species/"))
                    or re.search(r"(?<!relations)/vector/", u)):
                stale.append(f"{r.get('t')}:{r.get('n', '')[:40]} → {u[:60]}")
    check(not stale, "no stale /explorer/, /species/, /vector/ links in index")
    if stale:
        fail.append("stale index links: " + "; ".join(stale[:5]))

    # ---- 3. AI prompt / 前端 ----------------------------------------------
    chat_path = CHAT if CHAT.exists() else CHAT_LIVE
    chat = chat_path.read_text(encoding="utf-8", errors="ignore")
    check("/explore/" in chat, "chat prompt mentions /explore/")
    check("/viruspage/" in chat, "chat prompt mentions /viruspage/")
    stale_chat = [ln.strip() for ln in chat.splitlines()
                  if "/explorer/" in ln and "退役" not in ln and "retired" not in ln]
    check(not stale_chat, "chat prompt has no /explorer/ except retirement notes")
    if stale_chat:
        fail.append("stale chat lines: " + " | ".join(stale_chat[:3]))
    check("_virus_profile_info" in chat, "chat backend has profile snapshot injection")

    home = HOME.read_text(encoding="utf-8", errors="ignore")
    for t in ("disease:", "outbreak:", "regulation:"):
        check(t in home, f"homepage search type map has {t}")
    check("/explore/" in home, "homepage links /explore/")
    check("AI summary" in home, "homepage search chips mention AI summary")
    check("global_search_index.json" in home, "homepage fetches the global index")
    check("global_search_corpus.json" in home, "homepage lazy-loads the papers/genes shard")
    gw = (ROOT / "src/web/api_gateway/app.py").read_text(encoding="utf-8", errors="ignore")
    check("global_search_corpus.json" in gw, "API gateway searches core + corpus shard")
    live = CHAT_LIVE.read_text(encoding="utf-8", errors="ignore")
    for marker in ("_virus_profile_info", "/explore/", "context == 'diseases'",
                   "context == 'viruspage'", "page_url = str(data.get"):
        check(marker in live, f"live primer server has {marker}")
    live_stale = [ln.strip() for ln in live.splitlines()
                  if "/explorer/" in ln and "退役" not in ln and "retired" not in ln]
    check(not live_stale, "live primer server has no stale /explorer/ routes")

    ai = AI_JS.read_text(encoding="utf-8", errors="ignore")
    for ctx in ("explore", "diseases", "alerts", "regulatory", "taxa", "viruspage"):
        check(f"{ctx}:" in ai, f"AI assistant has {ctx} presets")
        check(f"context == '{ctx}'" in chat or f"context in ('explorer', '{ctx}')" in chat,
              f"chat backend has {ctx} persona")
    check("TYLCV" in ai, "AI assistant presets mention updated content")

    agent = AGENT.read_text(encoding="utf-8", errors="ignore")
    for task in ("taxablast", "evolution", "virus_profile", "surveillance_query",
                 "explore_query", "job_status", "docking_catalog", "sra_query"):
        check(f'"{task}":' in agent or f'"{task}": _' in agent,
              f"agent_api registers {task}")
    check("pvdb-agent-planner-v5" in agent, "agent planner version is v4")
    for label in ("TaxaBLAST", "TreeTime", "病毒档案", "疫情与检疫", "按维度探索"):
        check(label in agent, f"agent_api exposes {label} plan text")
    check("formatPlanResult" in ai and "taxablast" in ai,
          "AI assistant renders TaxaBLAST task results")
    check("planResultLinks" in ai and "evolution" in ai,
          "AI assistant renders evolution task links")

    PAGE_CONTEXTS = {
        "src/web/site/diseases/index.html": "diseases",
        "src/web/site/alerts/index.html": "alerts",
        "src/web/site/regulatory/index.html": "regulatory",
        "src/web/site/taxa/index.html": "taxa",
        "src/web/site/explore/index.html": "explore",
        "src/web/site/viruspage/index.html": "viruspage",
    }
    for rel, ctx in PAGE_CONTEXTS.items():
        p = ROOT / rel
        txt = p.read_text(encoding="utf-8", errors="ignore") if p.exists() else ""
        check(f'data-context="{ctx}"' in txt, f"{rel} loads AI assistant with {ctx} persona")

    # ---- report ------------------------------------------------------------
    payload = {"ok": ok, "warnings": warn, "fail": fail}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=1))
    else:
        for m in ok:
            print(f"[OK]   {m}")
        for m in warn:
            print(f"[WARN] {m}")
        for m in fail:
            print(f"[FAIL] {m}")
        print(f"\n{len(ok)} passed, {len(warn)} warnings, {len(fail)} failed")
    return 0 if not fail else 1


if __name__ == "__main__":
    sys.exit(main())
