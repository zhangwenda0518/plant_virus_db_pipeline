#!/usr/bin/env python3
"""Controlled task layer (plan -> confirm -> run) for the PlantVirusDB assistant.

This module gives the site-wide assistant a *minimal but real* L4 capability
without making it autonomous:

  1. ``POST /api/agent/plan``  turns a natural-language request into a small,
     deterministic task draft (no LLM is called here);
  2. the user must explicitly confirm the draft;
  3. ``POST /api/agent/run`` executes only allow-listed tools, never a
     user-supplied URL or command;
  4. every plan and every run appends one JSONL audit line, including the
     SHA-256 of the fixed planner prompt contract (``ai_log.jsonl``).

Task type ``research`` is a bounded multi-step variant: instead of one tool it
runs a fixed, read-only evidence loop (knowledge base -> local primer database
-> web evidence -> deterministic sufficiency check -> cited synthesis) in
``agent_research.py``.  No LLM is involved and the model never chooses tools.
``GET /api/agent/trace/<plan_id>`` returns that plan's JSONL rows for the
assistant's trace viewer.

The deterministic planner is intentional: it keeps "AI interprets / plans,
deterministic tools execute" honest, and it makes the manuscript's
``ai_log.jsonl`` + ``prompt SHA-256`` claims reproducible.  The planner prompt
is a fixed contract string whose hash is recorded even though the current
router does not send it to an LLM — any future model-backed planner must keep
the same contract (and therefore the same hash) or bump the version.

Integration is one call from the Flask app factory::

    from agent_api import register_agent_routes
    register_agent_routes(app)

Environment (read at registration time):
    PVDB_AI_LOG             audit log path        (default <module_dir>/ai_log.jsonl)
    PVDB_AGENT_PLAN_TTL     plan lifetime seconds (default 1800)
    PVDB_AGENT_MAX_FASTA    max FASTA bytes       (default 1 MiB)
    PVDB_PRIMER_DB          primer SQLite path    (default <module_dir>/primer_database.db)

The agent endpoints have no authentication of their own.  They are meant to be
reachable only through the site's reverse proxy; apply ``limit_req`` and a
2 MB body limit there (see AGENT_INTEGRATION.md).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, urlparse, parse_qs, unquote

from flask import Response, request

try:  # requests is already a dependency of the primer app
    import requests
except Exception:  # pragma: no cover - only when the dependency is missing
    requests = None


# ---------------------------------------------------------------------------
# Fixed planner contract (its SHA-256 is recorded in every plan and log row)
# ---------------------------------------------------------------------------

PLANNER_VERSION = "pvdb-agent-planner-v5"

PLANNER_PROMPT = """PLANTVIRUSDB CONTROLLED AGENT PLANNER v1
You are the deterministic planner contract for the PlantVirusDB AI assistant.
You may ONLY interpret the user request and draft a plan. You never execute
tools yourself, never invent database records, and never change the
allow-listed tool set.

Allowed task_type values:
  species_lookup    species / primer / taxonomy / host / structure fact lookup
  primer_design     design primers from user-supplied FASTA
  classify_contigs  identify viruses in user-supplied contigs
  taxablast         submit FASTA to the local ICTV TaxaBLAST job service
  evolution         submit accessions/FASTA to the TreeTime evolution service
  virus_profile     read the local 2026-12 virus profile (AI summary,
                    diseases, quarantine, outbreaks, control)
  surveillance_query  filter local official outbreaks and quarantine status
  explore_query     query the 11-dimension Explore hub aggregates
  job_status        read status of a TaxaBLAST / evolution / docking job
  docking_catalog   search the local docking receptor/ligand catalog
  sra_query         query the local SRA virus–host surveillance tables
  knowledge_query   conceptual, literature, or database-navigation question
  research          bounded multi-step research over the knowledge base, the
                    structured species profile and optional web evidence
  unsupported       no allow-listed tool can satisfy the request

Plan schema:
  plan_id, task_type, title, steps[], params{}, requires_confirmation,
  notes, prompt_sha256, created_at

Execution rule: every runnable plan requires explicit confirmation
({"confirm": true}) before an allow-listed tool is invoked. Unsupported
requests must be answered through the normal /api/chat assistant.

Allow-listed tools (fixed localhost origins, no user-supplied URLs):
  primer_db_sqlite   read-only SELECT on the local primer SQLite database
  primer_design_api  POST http://127.0.0.1:5000/api/design/upload
  identify_api       POST http://127.0.0.1:5004/identify/classify
  taxablast_api      POST http://127.0.0.1:5031/api/jobs (FASTA → ICTV TaxaBLAST)
  evolution_api      POST http://127.0.0.1:8072/submit (accessions/FASTA → TreeTime)
  virus_profile_local  read-only data/site/virus_pages/<slug>.json
  surveillance_local   read-only data/site/outbreak_context.json +
                       data/site/virus_regulatory_status.json
  explore_local        read-only data/site/explore/explore_index.json
  job_status_api     GET the fixed job-status endpoints of the three services
  docking_api        GET http://127.0.0.1:8700/api/catalog/{receptors,ligands}
  sra_api            GET http://127.0.0.1:5007/api/{virus,plant,insect}
  knowledge_api      POST http://127.0.0.1:5002/query
  research_pipeline  fixed, bounded orchestration of knowledge_api,
                     primer_db_sqlite (plus the local structured species
                     profile) and an optional read-only web-evidence tool;
                     it cannot call any other tool or URL

Never accept URLs, API keys, shell commands, or arbitrary SQL in params.
Audit: one JSONL line per plan and per run, with prompt_sha256 and
params_keys (key names only; never full FASTA and never secrets)."""

PLANNER_PROMPT += """

Additional task_type (2026-10-28):
  dataset_export  read-only reference-dataset task: filter the curated reference
                  table by species/host/year, return a host table plus
                  year/country aggregates, and FASTA/TSV download links.
Tool: reference_dataset (local curated reference table + FASTA; read-only).
"""

PROMPT_SHA256 = hashlib.sha256(PLANNER_PROMPT.encode("utf-8")).hexdigest()

MODULE_DIR = Path(__file__).resolve().parent

DEFAULT_LOG_PATH = MODULE_DIR / "ai_log.jsonl"
DEFAULT_PRIMER_DB = MODULE_DIR / "primer_database.db"
DEFAULT_PLAN_TTL = 1800          # seconds
DEFAULT_MAX_FASTA = 1024 * 1024  # 1 MiB

# Fixed allow-list.  These constants are the only URLs this module will call.
PRIMER_DESIGN_URL = "http://127.0.0.1:5000/api/design/upload"
IDENTIFY_URL = "http://127.0.0.1:5004/identify/classify"
# The deployment's knowledge server (port 5002) exposes POST /query; the public
# path is proxied as /knowledge/query.  Both local routes are allow-listed; the
# first is tried and a 404/405 falls back to the second.
KNOWLEDGE_URLS = (
    "http://127.0.0.1:5002/query",
    "http://127.0.0.1:5002/knowledge/query",
)
# 2026-12 new allow-listed job APIs (all localhost, fixed paths).
TAXABLAST_SUBMIT_URL = "http://127.0.0.1:5031/api/jobs"
TAXABLAST_STATUS_URL = "http://127.0.0.1:5031/api/jobs/"
EVOLUTION_SUBMIT_URL = "http://127.0.0.1:8072/submit"
EVOLUTION_STATUS_URL = "http://127.0.0.1:8072/jobs/"
EVOLUTION_TEMPORAL_URL = "http://127.0.0.1:8072/jobs/"
DOCKING_CATALOG_URL = "http://127.0.0.1:8700/api/catalog/"
DOCKING_STATUS_URL = "http://127.0.0.1:8700/api/job/"
DOCKING_HEALTH_URL = "http://127.0.0.1:8700/api/health"
SRA_API_URL = "http://127.0.0.1:5007/api/"

HTTP_TIMEOUT = 8.0          # design / identify submission is asynchronous
KNOWLEDGE_TIMEOUT = 20.0    # knowledge answer generation can be slow
MAX_QUERY_CHARS = 2000
MAX_SPECIES_CHARS = 120
MAX_PLANS_IN_MEMORY = 200  # drafts are short-lived; caps memory-held FASTA too
MAX_LOG_LIMIT = 500
MAX_TRACE_ENTRIES = 200    # response cap for GET /api/agent/trace/<plan_id>
MAX_TRACE_SCAN = 2000      # JSONL tail window scanned for one plan's rows

TOOL_BY_TASK = {
    "species_lookup": "primer_db_sqlite",
    "find_virus": "virus_search",
    "dataset_export": "reference_dataset",
    "primer_design": "primer_design_api",
    "classify_contigs": "identify_api",
    "knowledge_query": "knowledge_api",
    "research": "research_pipeline",
    # 2026-12: newly deployed tools / local content layers
    "taxablast": "taxablast_api",
    "evolution": "evolution_api",
    "virus_profile": "virus_profile_local",
    "surveillance_query": "surveillance_local",
    "explore_query": "explore_local",
    "job_status": "job_status_api",
    "docking_catalog": "docking_api",
    "sra_query": "sra_api",
    # 2026-12: phylodynamics (EvoTempo / DeepPoW) on evolution jobs
    "temporal_signal": "evotempo_temporal_api",
    "tdrp_analysis": "deeppow_mode_a_api",
    "unsupported": None,
}

ALLOWED_RUN_KEYS = {
    "species_lookup": {"species", "host", "query"},
    "find_virus": {"query", "family", "vector", "require_structure"},
    "dataset_export": {"query", "species", "host", "country", "year"},
    "primer_design": {"fasta", "sequence", "species"},
    "classify_contigs": {"fasta", "sequence"},
    "knowledge_query": {"query"},
    "research": {"query", "include_web", "max_steps"},
    "taxablast": {"fasta", "sequence", "blast_task", "max_target_seqs"},
    "evolution": {"fasta", "sequence", "accessions", "treetime", "title"},
    "virus_profile": {"species", "query"},
    "surveillance_query": {"query", "species", "country", "limit"},
    "explore_query": {"dimension", "query", "limit"},
    "job_status": {"job_id", "service"},
    "docking_catalog": {"query", "kind", "limit"},
    "sra_query": {"query", "species", "rank", "side", "limit"},
    "temporal_signal": {"job_id"},
    "tdrp_analysis": {"job_id"},
}

# The only run parameters that are not strings, and their value types.
# Everything else must be a string (the existing contract).
NON_STRING_RUN_KEYS = {
    "research": {"include_web": bool, "max_steps": int},
    "find_virus": {"require_structure": bool},
    "taxablast": {"max_target_seqs": int},
    "evolution": {"treetime": bool},
    "surveillance_query": {"limit": int},
    "explore_query": {"limit": int},
    "docking_catalog": {"limit": int},
    "sra_query": {"limit": int},
}
INT_RUN_BOUNDS = {
    ("taxablast", "max_target_seqs"): (1, 500),
    ("surveillance_query", "limit"): (1, 50),
    ("explore_query", "limit"): (1, 50),
    ("docking_catalog", "limit"): (1, 50),
    ("sra_query", "limit"): (1, 50),
}
RESEARCH_MAX_STEPS_LIMIT = 5


# ---------------------------------------------------------------------------
# Intent routing (deterministic, no LLM)
# ---------------------------------------------------------------------------

_RE_DESIGN = re.compile(
    r"(?:\b(?:design|designing|develop|developing|create|make|synthesi[sz]e|synthesi[sz]ing)\b"
    r"[^.!?\n]{0,48}\b(?:primers?|oligos?|assays?|pcr|qpcr)\b"
    r"|\b(?:primers?|oligos?|pcr|qpcr)\b[^.!?\n]{0,24}\b(?:design(?:ed|ing)?|development|synthesis)\b"
    r"|设计[^。！？\n]{0,16}引物|引物[^。！？\n]{0,10}设计"
    r"|(?:帮我|请)?设计(?:一对|几对|新的)?引物)",
    re.IGNORECASE,
)

_RE_CLASSIFY_STRONG = re.compile(
    r"(?:\bcontigs?\b"
    r"|\bmetagenomic\s+(?:reads|assembly|profiling|binning)\b"
    r"|\b(?:classify|identify)\s+(?:my|this|these|the|a|an)\b"
    r"|\b(?:classify|identify)\b[^?\n]{0,40}\b(?:fasta|sequences?|contigs?|reads?|virus(?:es)?)\b"
    r"|\b(?:my|this|these)\s+(?:sequence|sequences|fasta|contigs?)\b"
    r"|\b(?:what|which)\s+virus(?:es)?\s+(?:is|are)\s+(?:in|present|this|my|these|there)\b"
    r"|宏基因组|(?:鉴定|分类)(?:一下|这个|这些|我的|这条)|我的(?:序列|contig)"
    r"|这条(?:序列|contig)|什么病毒|哪种病毒)",
    re.IGNORECASE,
)

_RE_PRIMER_LOOKUP_STRONG = re.compile(
    r"(?:\b(?:best|good|recommended|top|list|show|find|search|lookup|look up|available)\b"
    r"[^?\n]{0,40}\b(?:primers?|primer pairs?)\b"
    r"|\b(?:primers?|primer pairs?)\b[^?\n]{0,30}\b(?:available|exist|in the database)\b"
    r"|\bwhich\s+primers?\s+(?:are|is|should|can|could|to|for|do)\b"
    r"|\bwhere\s+(?:can|do|to)\b[^?\n]{0,30}\b(?:primers?|find)\b"
    r"|(?:列出|显示|查找|检索|有没有|哪些|最好的|推荐)[^。！？\n]{0,16}引物"
    r"|引物[^。！？\n]{0,10}(?:有哪些|有没有|列表))",
    re.IGNORECASE,
)

# 2026-12: new tool intents.  Strong keywords only; ordinary questions must
# keep falling through to knowledge_query.
_RE_TAXABLAST = re.compile(
    r"\btaxablast\b|\b(?:blastn|blastp|blastx|megablast|dc-megablast)\b"
    r"|\bblast\b[^?\n]{0,40}\b(?:reference|ictv|plant virus|database)\b"
    r"|(?:blast|比对)[^。！？\n]{0,20}(?:参考库|参考序列|ICTV|分类)",
    re.IGNORECASE,
)

_RE_EVOLUTION = re.compile(
    r"\btreetime\b|\bmolecular\s+clock\b|\bphylogeograph\w*\b"
    r"|\btime[\s\-]+tree\b|\bdated\s+tree\b|\bevolutionary\s+rate\b"
    r"|进化分析|时间树|时间尺度|分子钟|系统发育地理|迁移地图|进化速率",
    re.IGNORECASE,
)

_RE_TEMPORAL = re.compile(
    r"\b(?:temporal[\s\-]?signal|evo?tempo|mantel\s+test|root[\s\-]?to[\s\-]?tip|\brtt\b)"
    r"|时间信号|时间[-—]?遗传关联|根到叶|时间结构",
    re.IGNORECASE,
)

_RE_TDRP = re.compile(
    r"\b(?:tdrp|deeppow|time[\s\-]depend\w*\s+rate|prisoner\s+of\s+war|pow\s+calibration)\b"
    r"|时间依赖|速率衰减|时间依赖性速率|TDRP\s*诊断",
    re.IGNORECASE,
)

_RE_PROFILE_TASK = re.compile(
    r"\b(?:virus|species|pathogen)\s+profile\b|\bAI\s+summary\b"
    r"|\b(?:quarantine|regulatory)\s+(?:status|records?)\b"
    r"|\bwhich\s+countries\s+(?:regulate|list|quarantine)\b"
    r"|病毒档案|病毒综述|AI\s*综述|检疫状态|哪些国家.{0,12}(?:检疫|管控|管制)"
    r"|(?:病害|疫情|防控).{0,8}(?:记录|清单|关联)",
    re.IGNORECASE,
)

_RE_SRA = re.compile(
    r"\bSRA\b|\bSRA\s+(?:monitor|surveillance|virus|host|runs?)\b"
    r"|SRA监测|SRA\s*监测|转录组监测",
    re.IGNORECASE,
)

_RE_SURVEILLANCE = re.compile(
    r"\boutbreaks?\b|\b(?:official\s+)?alerts?\b|\bquarantine\s+status\b"
    r"|\bregulat(?:e|ed|ion)\b[^?\n]{0,30}\b(?:virus|viruses|pest|list|status)\b"
    r"|\bwhich\s+countries\s+regulat(?:e|ed)\b|\bRNQP\b"
    r"|疫情|预警|检疫|管控状态|官方通报|有害生物",
    re.IGNORECASE,
)

_RE_EXPLORE = re.compile(
    r"\bexplore\s+by\b|\btop\s+(?:countries|hosts|vectors|families)\b"
    r"|\bwhich\s+(?:country|countries|host|hosts|vector|family)\b[^?\n]{0,30}\bmost\b"
    r"|\b(?:country|host|vector|transmission|symptom)\s+distribution\b"
    r"|按维度|哪个国家|哪些国家最多|宿主分布|传播方式分布|症状分布",
    re.IGNORECASE,
)

_RE_NAVIGATION = re.compile(
    r"^\s*(?:where|how\s+do\s+i\s+find|how\s+to\s+find)\b|在哪里|哪里可以|在哪查|怎么找",
    re.IGNORECASE,
)

_RE_JOB_STATUS = re.compile(
    r"\bjob\s+(?:status|id|result)\b|\bcheck\s+(?:the\s+)?job\b"
    r"|\btask\s+status\b|任务状态|任务结果|查任务|job[_\s:：#-]*([A-Za-z0-9_-]{4,})",
    re.IGNORECASE,
)

_RE_DOCKING_CATALOG = re.compile(
    r"\bdocking\s+(?:catalog|receptors?|ligands?)\b"
    r"|\bavailable\s+(?:receptors?|ligands?)\b"
    r"|对接.{0,8}(?:受体|配体|目录)|有哪些受体|配体目录",
    re.IGNORECASE,
)

_RE_EXPLAIN = re.compile(
    r"^(?:\s*(?:please\s+)?(?:explain|describe|define|interpret|compare)\b"
    r"|\s*what\s+(?:is|are|does|do)\b"
    r"|\s*what's\b"
    r"|\s*why\b"
    r"|\s*how\s+(?:do|does|did|can|could|should|would|is|are|were|was|to)\b"
    r"|\s*which\s+[^?\n]{0,40}\b(?:should|better|best|recommend)\b"
    r"|\s*(?:what|which)\b[^?\n]{0,60}\b(?:mean|means|meaning|difference|differ|work|works|choose)\b"
    r"|\s*(?:解释|说明|介绍|什么是|为何|为什么|如何|怎么|怎样|区别|含义|原理|机制|应该选|怎么选|推荐))",
    re.IGNORECASE,
)

# Research intent.  Checked before the generic explain/knowledge routes because
# phrases like "literature review of ..." would otherwise look like a question.
# Ordinary questions ("explain ...", "what is ...") must NOT match this.
_RE_RESEARCH = re.compile(
    r"(?:\bdeep\s+research\b"
    r"|\bresearch\s+(?:report|brief|summary|synthesis)\b"
    r"|\bliterature\s+(?:review|survey|summary)\b"
    r"|\bsystematic\s+review\b"
    r"|\bstate[\s\-]+of[\s\-]+the[\s\-]+art\b"
    r"|\bevidence\s+(?:review|synthesis)\b"
    r"|\bresearch\s*:"
    r"|综述|调研|研究进展|研究现状|深读|文献总结|文献综述|现状综述|证据综述)",
    re.IGNORECASE,
)

_RE_ONEKP = re.compile(
    r"\bonekp\b[^?\n]{0,40}\b(?:association|pair|record)\b"
    r"|\b(?:known|novel|recorded)\s+association\b"
    r"|\bknown\s+or\s+novel\b",
    re.IGNORECASE,
)

_RE_FIND = re.compile(
    r"\bname\s+(?:a|one|some)\s+virus(?:es)?\b"
    r"|\bwhich\s+virus(?:es)?\b[^?\n]{0,60}\b(?:transmitted|family|structure)\b"
    r"|\bfind\s+(?:a\s+)?virus\b",
    re.IGNORECASE,
)

_RE_PROFILE = re.compile(
    r"(?:\b(?:which|what|list|show)\b[^?\n]{0,60}\b(?:hosts?|vectors?|host range|transmitted by)\b)"
    r"|(?:\bhow many\b[^?\n]{0,60}\b(?:pdb|alphafold|afdb|rvpsd|structures?|models?)\b)"
    r"|(?:\b(?:family|genus|taxonomy)\b[^?\n]{0,40}\b(?:of|for|does|is|belong)\b)"
    r"|(?:哪个科|什么科|哪个属|什么属|寄主|宿主|介体)",
    re.IGNORECASE,
)

_RE_SITE_DATA = re.compile(
    r"(?:(?:what|which)\s+(?:data|databases?|resources?|content)\b[^?\n]{0,40}"
    r"\b(?:offer|available|provide|contain|include)\b"
    r"|(?:site|hub)\s+(?:offer|provide|contain)s?\b"
    r"|(?:网站|站内|平台)[^。！？\n]{0,12}(?:数据|内容|资源)"
    r"|(?:有哪些|收录)[^。！？\n]{0,12}(?:数据|物种|引物))",
    re.IGNORECASE,
)

_RE_DB_FACT = re.compile(
    r"\b(?:primers?|primer pairs?|species|taxa|taxonomy|famil(?:y|ies)|genera|genus"
    r"|database|databases|records?|papers?|literature)\b"
    r"|引物|物种|分类|数据库|文献|论文",
    re.IGNORECASE,
)

_RE_QUESTION = re.compile(
    r"\?|？|^\s*(?:what|how|why|when|where|who|which|can|could|do|does|is|are|should|explain|describe|tell)\b"
    r"|(?:什么|如何|怎么|为什么|哪些|哪里|是否|能否|可以|解释|介绍|区别|含义)",
    re.IGNORECASE,
)


def route_intent(message: str, page_anchor: bool = False) -> str:
    """Deterministic intent router.  Order encodes precedence."""
    text = (message or "").strip()
    if not text:
        return "unsupported"
    if _RE_DESIGN.search(text):
        return "primer_design"
    explain = bool(_RE_EXPLAIN.search(text))
    anchor = _has_data_anchor(text) if explain else True
    # Explicit TaxaBLAST/BLAST wording wins over the generic "this FASTA"
    # classify regex; explanatory questions without data stay in knowledge.
    if _RE_TAXABLAST.search(text) and anchor:
        return "taxablast"
    if _RE_CLASSIFY_STRONG.search(text):
        return "classify_contigs"
    if _RE_TEMPORAL.search(text):
        return "temporal_signal"
    if _RE_TDRP.search(text):
        return "tdrp_analysis"
    if _RE_EVOLUTION.search(text) and anchor:
        return "evolution"
    if _RE_JOB_STATUS.search(text):
        return "job_status"
    if _RE_SRA.search(text) and not _RE_NAVIGATION.search(text):
        return "sra_query"
    if _RE_NAVIGATION.search(text):
        return "knowledge_query"
    if _RE_SURVEILLANCE.search(text) and (anchor or page_anchor):
        return "surveillance_query"
    if _RE_PROFILE_TASK.search(text) and (anchor or page_anchor):
        return "virus_profile"
    if _RE_EXPLORE.search(text):
        return "explore_query"
    if _RE_DOCKING_CATALOG.search(text) and anchor:
        return "docking_catalog"
    if _RE_PRIMER_LOOKUP_STRONG.search(text):
        return "species_lookup"
    # Research before the generic explain/knowledge routes: an explicit
    # "literature review / 综述 / 调研" request is a multi-step evidence task,
    # not an ordinary question.
    if _RE_RESEARCH.search(text):
        return "research"
    if _RE_DATASET.search(text) and not re.search("引物|primer", text, re.IGNORECASE):
        return "dataset_export"
    if _RE_FIND.search(text):
        return "find_virus"
    if _RE_ONEKP.search(text):
        return "species_lookup"
    if _RE_PROFILE.search(text):
        return "species_lookup"
    if _RE_EXPLAIN.search(text):
        return "knowledge_query"
    if _RE_SITE_DATA.search(text):
        return "species_lookup"
    if _RE_DB_FACT.search(text):
        return "species_lookup"
    if _RE_QUESTION.search(text):
        return "knowledge_query"
    return "unsupported"


# ---------------------------------------------------------------------------
# Parameter extraction
# ---------------------------------------------------------------------------

_FASTA_RE = re.compile(r"(^>[^\n]*\n(?:[^>\n][^\n]*(?:\n|$))*)", re.MULTILINE)
_LATIN_BINOMIAL_RE = re.compile(r"\b([A-Z][a-z]{2,}(?:\s+[a-z][a-z\-]{2,}){1,4})\b")

_STOP_NAMES = {
    "", "pcr", "qpcr", "the", "a", "an", "this", "that", "these", "those",
    "my", "our", "it", "them", "virus", "viruses", "plant", "plants",
    "primer", "primers", "sequence", "sequences", "data", "database",
    "literature", "paper", "papers", "family", "families", "taxonomy",
    "species", "protein", "proteins",
}
_BAD_NAME_FIRST = {
    "how", "what", "which", "where", "when", "why", "who", "show", "list",
    "find", "search", "lookup", "look", "explain", "describe", "tell",
    "give", "get", "can", "could", "should", "is", "are", "do", "does",
    "design", "make", "please", "latest", "main", "all", "any", "best",
}


def _clean_species(value: str) -> str:
    s = (value or "").strip().strip("\"'“”‘’.,;:()[]{}")
    s = re.sub(r"^(?:the|a|an|this|that|these|those|my|our)\s+", "", s, flags=re.IGNORECASE)
    s = re.sub(
        r"\s+(?:primers?|primer|sequences?|data|info|information|records?|please)$",
        "",
        s,
        flags=re.IGNORECASE,
    ).strip()
    if s.lower().strip(".,;:()[]") in _STOP_NAMES:
        return ""
    return s[:MAX_SPECIES_CHARS]


def _plausible_name(value: str) -> bool:
    words = (value or "").split()
    if not words or len(words) > 8:
        return False
    first = words[0].lower().strip(".,;:()[]\"'")
    return first not in _BAD_NAME_FIRST


def extract_species(message: str) -> str:
    """Best-effort species/name extraction for a lookup plan (no LLM)."""
    text = message or ""

    m = re.search(r"[\"“”'‘’]\s*([^\"“”'‘’]{2,80}?)\s*[\"“”'‘’]", text)
    if m:
        cleaned = _clean_species(m.group(1))
        if cleaned and _plausible_name(cleaned):
            return cleaned

    # "Which family does <name> belong to?" / "Does <name> infect ...?"
    m = re.search(
        r"\bdoes\s+([A-Z][A-Za-z0-9'’.\- ]{2,80}?)\s+"
        r"(?:belong|have|infect|cause|occur|appear)\b",
        text,
        re.IGNORECASE,
    )
    if m:
        cleaned = _clean_species(m.group(1))
        if cleaned and _plausible_name(cleaned):
            return cleaned

    # "... structures are available for <name> in total?"
    m = re.search(
        r"\bavailable for\s+([A-Z][A-Za-z0-9'’.\- ]{2,80}?)"
        r"(?=\s+in total\b|[,.?!;:()\[\]]|$)",
        text,
        re.IGNORECASE,
    )
    if m:
        cleaned = _clean_species(m.group(1))
        if cleaned and _plausible_name(cleaned):
            return cleaned

    m = re.search(
        r"\b(?:for|of|about|on)\s+(?:the\s+)?([A-Za-z][A-Za-z0-9'’.\- ]{1,80}?)"
        r"(?=\s+(?:in|with|from|using|that|which|and|or|to|for|by)\b|[,.?!;:()\[\]]|$)",
        text,
        re.IGNORECASE,
    )
    if m:
        cleaned = _clean_species(m.group(1))
        if cleaned and _plausible_name(cleaned):
            return cleaned

    # "<name> primers" (e.g. "CMV primers")
    m = re.search(
        r"([A-Z][A-Za-z0-9'’.\-]*(?:\s+[A-Za-z0-9'’.\-]+){0,6})\s+primers?\b",
        text,
    )
    if m:
        cleaned = _clean_species(m.group(1))
        if cleaned and _plausible_name(cleaned):
            return cleaned

    m = re.search(
        r"(?:查询|查找|检索|关于|有没有|列出|找一下|找)\s*"
        r"([\u4e00-\u9fffA-Za-z0-9\-]{2,40}?)(?=的|相关|引物|序列|信息|记录|$)",
        text,
    )
    if m:
        cleaned = _clean_species(m.group(1))
        if cleaned and _plausible_name(cleaned):
            return cleaned

    m = _LATIN_BINOMIAL_RE.search(text)
    if m:
        cleaned = _clean_species(m.group(1))
        if cleaned and _plausible_name(cleaned):
            return cleaned
    return ""


def extract_onekp_pair(message: str) -> Tuple[str, str]:
    """Extract (virus, host) from an OneKP association question."""
    text = message or ""
    patterns = (
        r"Is\s+(.+?)\s*[–—\-]\s*(.+?)\s+(?:a|an)\s+"
        r"(?:known|novel|recorded)(?:\s+or\s+(?:known|novel|recorded))?\s+association",
        r"association\s+between\s+(.+?)\s+and\s+(.+?)(?:[?.]|$)",
        r"(.+?)\s*[–—\-]\s*(.+?)\s+in\s+OneKP",
    )
    for pattern in patterns:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            virus = _clean_species(m.group(1))
            host = _clean_species(m.group(2))
            virus = re.sub(r"^(?:is|does|whether)\s+", "", virus, flags=re.IGNORECASE)
            host = re.sub(
                r"\s+(?:a|an)\s+(?:known|novel|recorded)(?:\s+or\s+(?:known|novel|recorded))?\s+association.*$",
                "", host, flags=re.IGNORECASE,
            )
            if virus and host:
                return virus, host
    return "", ""


def extract_find_params(message: str) -> Dict[str, Any]:
    """Extract family / vector / structure requirement for a multi-hop find."""
    text = message or ""
    family = ""
    m = re.search(
        r"\b(?:family|in\s+the\s+family)\s+([A-Z][A-Za-z0-9]+(?:viridae|ceae|virales))\b",
        text,
    )
    if not m:
        m = re.search(r"\b([A-Z][A-Za-z0-9]+(?:viridae|ceae|virales))\b", text)
    if m:
        family = m.group(1)
    vector = ""
    m = re.search(
        r"\btransmitted\s+by\s+(.+?)(?=\s+and\b|\s+with\b|\s+that\b|[?.]|$)",
        text,
        re.IGNORECASE,
    )
    if m:
        vector = _clean_species(m.group(1))
    return {
        "family": family,
        "vector": vector,
        "require_structure": bool(re.search(r"\bstructures?|models?\b", text, re.IGNORECASE)),
    }


def extract_fasta(message: str) -> str:
    m = _FASTA_RE.search(message or "")
    return (m.group(1).strip() if m else "")


_RE_ACCESSION = re.compile(r"\b[A-Za-z]{1,4}_?\d{5,}(?:\.\d+)?\b")
_BLAST_TASKS = ("blastn", "megablast", "dc-megablast", "blastp", "blastx")
_EXPLORE_DIMENSIONS = {
    "country": ("countries", "国家 / 地区", "Country / region"),
    "time": ("time", "时间段", "Time period"),
    "host": ("hosts", "宿主", "Host plant"),
    "genome": ("genome", "分子类型", "Molecular type"),
    "structure": ("structure", "节段结构", "Genome structure"),
    "symptom": ("symptoms", "症状", "Symptom"),
    "taxonomy": ("taxonomy", "科属", "Family & genus"),
    "vector": ("vectors", "媒介", "Vector"),
    "transmission": ("transmission", "传播方式", "Transmission mode"),
    "control": ("control", "管控方式", "Control & regulation"),
    "quarantine": ("quarantine", "检疫病毒", "Quarantine viruses"),
}
_DIM_WORDS = {
    "country": ("country", "countries", "国家", "地区", "地理"),
    "time": ("time", "year", "年代", "时间", "趋势"),
    "host": ("host", "宿主", "寄主"),
    "genome": ("genome", "molecular", "dna", "rna", "分子类型"),
    "structure": ("segmented", "segment", "节段", "结构"),
    "symptom": ("symptom", "症状"),
    "taxonomy": ("taxonomy", "family", "genus", "科", "属"),
    "vector": ("vector", "媒介", "介体"),
    "transmission": ("transmission", "传播"),
    "quarantine": ("quarantine", "检疫", "regulatory", "regulated"),
    "control": ("control", "管控", "防控"),
}


def _page_species(page_url: str) -> str:
    """Virus named by the current page URL (?name= / ?q= / /virus/<slug>/)."""
    if not page_url:
        return ""
    try:
        parsed = urlparse(page_url)
        qs = parse_qs(parsed.query)
        nm = next((qs[k][0] for k in ("name", "q", "v", "virus") if qs.get(k)), "")
        if nm:
            return _resolve_species_name(unquote(nm))
        if "/virus/" in parsed.path:
            slug = parsed.path.split("/virus/", 1)[1].split("/", 1)[0]
            try:
                import species_profile
                bundle = species_profile.virus_bundle(slug.replace("-", " "))
                return bundle.get("name") or ""
            except Exception:
                return ""
    except Exception:
        return ""
    return ""


def _has_data_anchor(text: str) -> bool:
    """True when the message carries a concrete virus/FASTA/accession to query.

    Explanatory questions ("what is TaxaBLAST?", "什么是检疫") have no anchor and
    must stay in knowledge_query instead of drafting an empty data task.
    """
    if extract_fasta(text) or extract_accessions(text):
        return True
    return bool(_resolve_species_name(text))


def _resolve_species_name(message: str) -> str:
    """Resolve common name / acronym / ICTV name using the 2026-12 profile index."""
    try:
        import species_profile
        name = species_profile.resolve_name(message)
        if name:
            return _clean_species(name)
    except Exception:
        pass
    return _clean_species(extract_species(message))


def extract_accessions(message: str) -> List[str]:
    """Extract GenBank accessions from 'accessions: ...' or the whole message."""
    text = message or ""
    m = re.search(r"accessions?\s*[:：]\s*([^\n]+)", text, re.IGNORECASE)
    chunk = m.group(1) if m else text
    toks = _RE_ACCESSION.findall(chunk)
    out: List[str] = []
    for tok in toks:
        up = tok.upper()
        if up not in out:
            out.append(up)
        if len(out) >= 50:
            break
    return out


def detect_blast_task(message: str) -> str:
    low = (message or "").lower()
    for task in _BLAST_TASKS:
        if task in low:
            return task
    if re.search(r"\bblastp\b|蛋白", low):
        return "blastp"
    if re.search(r"\bblastx\b|六框", low):
        return "blastx"
    return "blastn"


def detect_explore_dimension(message: str) -> str:
    low = (message or "").lower()
    for dim, words in _DIM_WORDS.items():
        if any(w in low for w in words):
            return dim
    return ""


def extract_job_status_params(message: str) -> Tuple[str, str]:
    """Return (job_id, service). service is taxablast|evolution|docking|''."""
    text = message or ""
    m = re.search(r"\b(vgv_[A-Za-z0-9_]+)\b", text)
    job_id = m.group(1) if m else ""
    if not job_id:
        m = re.search(r"\bjob[_ :：#-]*([A-Za-z0-9_-]{4,})\b", text, re.IGNORECASE)
        if m and m.group(1).lower() not in ("status", "result", "query", "id", "task"):
            job_id = m.group(1)
    if not job_id:
        m = re.search(r"\b([A-Za-z0-9_-]{6,})\s*$", text)
        if m and m.group(1).lower() not in ("status", "result", "please", "task"):
            job_id = m.group(1)
    low = text.lower()
    service = ""
    if "taxablast" in low:
        service = "taxablast"
    elif "evolution" in low or "treetime" in low or "进化" in text:
        service = "evolution"
    elif "docking" in low or "对接" in text:
        service = "docking"
    return job_id, service


# ---------------------------------------------------------------------------
# Time / logging helpers
# ---------------------------------------------------------------------------

def _utc_now_iso() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _iso_from_epoch(ts: float) -> str:
    return (
        datetime.fromtimestamp(ts, tz=timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _safe_request_id(value: Optional[str]) -> str:
    if value:
        v = str(value).strip()
        if re.fullmatch(r"[A-Za-z0-9._\-]{8,64}", v):
            return v
    return uuid.uuid4().hex


def _now_request_id() -> str:
    return _safe_request_id(request.headers.get("X-Request-ID"))


def _safe_error(value: Any, limit: int = 300) -> str:
    text = str(value or "").replace("\n", " ").strip()
    return text[:limit]


_LOG_LOCK = threading.Lock()


def _safe_keys(keys: Any) -> List[str]:
    """Bounded key-name list for logs (never values, never unbounded input)."""
    if isinstance(keys, dict):
        keys = list(keys.keys())
    if not isinstance(keys, (list, tuple, set)):
        return []
    return sorted({str(k)[:64] for k in keys})[:40]


def _append_log(cfg: Dict[str, Any], entry: Dict[str, Any], app=None) -> None:
    """Append one UTF-8 JSON line.  Logging must never break a request."""
    record = {
        "ts": _utc_now_iso(),
        "request_id": entry.get("request_id"),
        "event": entry.get("event"),
        "task_type": entry.get("task_type"),
        "prompt_sha256": PROMPT_SHA256,
        "planner_version": PLANNER_VERSION,
        "params_keys": _safe_keys(entry.get("params_keys")),
        "tool": entry.get("tool"),
        "status": entry.get("status"),
        "error": _safe_error(entry.get("error")) if entry.get("error") else None,
        "duration_ms": int(entry.get("duration_ms") or 0),
        # Research step entries pass "summary"; older events pass
        # "output_summary".  Either way the row keeps one bounded summary.
        "output_summary": _safe_error(
            entry.get("output_summary") or entry.get("summary"), 500
        ) or None,
    }
    plan_id = entry.get("plan_id")
    if plan_id:
        record["plan_id"] = plan_id
    # Optional structured fields used by the research trace viewer.  Existing
    # events never set them, so their log schema is unchanged.
    run_id = entry.get("run_id")
    if isinstance(run_id, str) and re.fullmatch(r"[A-Za-z0-9._\-]{8,64}", run_id):
        record["run_id"] = run_id
    step = entry.get("step")
    if isinstance(step, int) and not isinstance(step, bool) and 0 <= step <= 1000:
        record["step"] = step
    state_digest = entry.get("state_digest")
    if isinstance(state_digest, str) and state_digest.strip():
        record["state_digest"] = _safe_error(state_digest, 200)
    termination = entry.get("termination")
    if isinstance(termination, str) and termination.strip():
        record["termination"] = _safe_error(termination, 40)
    log_path: Path = cfg["log_path"]
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        with _LOG_LOCK:
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
    except Exception as exc:  # pragma: no cover - disk/permission failures
        if app is not None:
            try:
                app.logger.warning("agent log write failed: %s", exc)
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Plan store
# ---------------------------------------------------------------------------

_PLANS: Dict[str, Dict[str, Any]] = {}
_PLANS_LOCK = threading.RLock()


def _cleanup_plans(cfg: Dict[str, Any], now: Optional[float] = None) -> int:
    now = time.time() if now is None else now
    with _PLANS_LOCK:
        expired = [
            pid
            for pid, entry in _PLANS.items()
            if entry["_expires_epoch"] <= now
        ]
        for pid in expired:
            _PLANS.pop(pid, None)
        while len(_PLANS) > MAX_PLANS_IN_MEMORY:
            oldest = min(_PLANS.items(), key=lambda kv: kv[1]["_created_epoch"])[0]
            _PLANS.pop(oldest, None)
        return len(_PLANS)


# ---------------------------------------------------------------------------
# Plan construction
# ---------------------------------------------------------------------------

_TASK_TITLES = {
    "species_lookup": (
        "Look up species / database records",
        "查询物种 / 数据库记录",
    ),
    "find_virus": (
        "Find viruses by family / vector / structure",
        "按科 / 介体 / 结构筛选病毒",
    ),
    "dataset_export": (
        "Export reference records + host/time/space summary",
        "导出参考记录 + 宿主/时间/空间汇总",
    ),
    "primer_design": (
        "Design primers from a FASTA sequence",
        "从 FASTA 序列设计引物",
    ),
    "classify_contigs": (
        "Classify contigs (virus identification)",
        "Contig 分类（病毒鉴定）",
    ),
    "knowledge_query": (
        "Answer a knowledge question",
        "回答知识性问题",
    ),
    "research": (
        "Multi-step research (bounded, read-only)",
        "多步研究（受限、只读）",
    ),
    "taxablast": (
        "ICTV TaxaBLAST classification",
        "ICTV TaxaBLAST 分类比对",
    ),
    "evolution": (
        "TreeTime evolution analysis",
        "TreeTime 进化分析（年代树/迁移）",
    ),
    "virus_profile": (
        "Virus profile: AI summary, diseases, quarantine",
        "病毒档案：AI 综述、病害、检疫",
    ),
    "surveillance_query": (
        "Outbreak & quarantine query",
        "疫情与检疫查询",
    ),
    "explore_query": (
        "Explore by dimension",
        "按维度探索",
    ),
    "job_status": (
        "Check a job's status",
        "查询任务状态",
    ),
    "docking_catalog": (
        "Docking receptor/ligand catalog",
        "对接受体/配体目录",
    ),
    "sra_query": (
        "SRA virus–host surveillance query",
        "SRA 病毒-宿主监测查询",
    ),
    "temporal_signal": (
        "Temporal signal diagnostics (EvoTempo Mantel + RTT)",
        "时间信号诊断（EvoTempo Mantel + RTT）",
    ),
    "tdrp_analysis": (
        "TDRP diagnostics (DeepPoW Mode A)",
        "TDRP 时间依赖速率诊断（DeepPoW Mode A）",
    ),
    "unsupported": (
        "No allow-listed tool matches this request",
        "没有匹配的受控工具",
    ),
}

_TASK_STEPS = {
    "species_lookup": (
        [
            "Parse the requested species or database fact.",
            "Query the local primer SQLite database read-only.",
            "Return matching species, primer counts and browse links.",
        ],
        [
            "解析请求中的物种或数据库事实。",
            "以只读方式查询本地引物 SQLite 数据库。",
            "返回匹配物种、引物数量与浏览链接。",
        ],
    ),
    "find_virus": (
        [
            "Parse the requested virus family, vector and structure requirement.",
            "Search the local virus-vector-host table for matching viruses.",
            "Check the local structure index and return candidate viruses.",
        ],
        [
            "解析请求中的病毒科、介体与结构要求。",
            "在本地病毒—媒介—宿主表中检索匹配病毒。",
            "检查本地结构索引并返回候选病毒。",
        ],
    ),
    "dataset_export": (
        [
            "Parse species / host / year filters.",
            "Filter the curated reference table (9,183 records) read-only.",
            "Return host table, year/country aggregates and FASTA/TSV download links.",
        ],
        [
            "解析物种 / 宿主 / 年份筛选条件。",
            "以只读方式筛选精选参考表（9,183 条记录）。",
            "返回宿主表、年份/国家汇总与 FASTA/TSV 下载链接。",
        ],
    ),
    "primer_design": (
        [
            "Validate the submitted FASTA (at most the configured size limit).",
            "Submit it to the local primer design service.",
            "Return a design job id that can be tracked on the design page.",
        ],
        [
            "校验提交的 FASTA（不超过配置的大小上限）。",
            "提交到本地引物设计服务。",
            "返回可在设计页面跟踪的任务 ID。",
        ],
    ),
    "classify_contigs": (
        [
            "Validate the submitted FASTA contigs.",
            "Submit them to the local Identify classification service.",
            "Return a classification job id that can be tracked on the Virus-Identify page.",
        ],
        [
            "校验提交的 FASTA contigs。",
            "提交到本地 Identify 分类服务。",
            "返回可在病毒鉴定页面跟踪的任务 ID。",
        ],
    ),
    "taxablast": (
        [
            "Validate the submitted FASTA and choose the BLAST task.",
            "Submit it to the local ICTV TaxaBLAST job service.",
            "Return a job id, status URL and result download link.",
        ],
        [
            "校验 FASTA 并选择 BLAST 任务类型。",
            "提交到本地 ICTV TaxaBLAST 任务服务。",
            "返回任务 ID、状态链接与结果下载链接。",
        ],
    ),
    "evolution": (
        [
            "Validate 3–50 accessions or the submitted FASTA.",
            "Submit the job to the local MAFFT + FastTree + TreeTime service.",
            "Return a job id and links to the dated tree / migration result.",
        ],
        [
            "校验 3–50 个 accession 或提交的 FASTA。",
            "提交到本地 MAFFT + FastTree + TreeTime 服务。",
            "返回任务 ID 与年代树/迁移结果链接。",
        ],
    ),
    "virus_profile": (
        [
            "Resolve the virus name against the 2026-12 profile index.",
            "Read the local profile bundle: AI Summary, diseases, quarantine, outbreaks, control.",
            "Return structured rows plus profile / static-page / Explore links.",
        ],
        [
            "把病毒名解析到 2026-12 档案索引。",
            "读取本地档案：AI 综述、病害、检疫、疫情、防控。",
            "返回结构化记录与档案/实体页/Explore 链接。",
        ],
    ),
    "surveillance_query": (
        [
            "Parse the virus / country / query filters.",
            "Filter the local official-outbreak and quarantine-status tables.",
            "Return official events, quarantine rows and source links.",
        ],
        [
            "解析病毒/国家/查询条件。",
            "筛选本地官方疫情表与检疫状态表。",
            "返回官方事件、检疫记录与来源链接。",
        ],
    ),
    "explore_query": (
        [
            "Detect the requested Explore dimension.",
            "Read the local explore_index.json aggregates.",
            "Return top rows, totals and the dimension-page link.",
        ],
        [
            "识别请求的 Explore 维度。",
            "读取本地 explore_index.json 汇总。",
            "返回 Top 行、总量与维度页链接。",
        ],
    ),
    "job_status": (
        [
            "Parse the job id and service.",
            "Query the fixed local job-status endpoint.",
            "Return status, progress and result links (no new job).",
        ],
        [
            "解析任务 ID 与服务。",
            "查询固定本地任务状态接口。",
            "返回状态、进度与结果链接（不创建新任务）。",
        ],
    ),
    "docking_catalog": (
        [
            "Parse the receptor/ligand query.",
            "Search the local docking catalog on :8700.",
            "Return totals and top catalog entries (no docking job).",
        ],
        [
            "解析受体/配体查询。",
            "检索 :8700 的本地对接目录。",
            "返回总量与 Top 条目（不启动对接任务）。",
        ],
    ),
    "sra_query": (
        [
            "Resolve the virus name and rank (species/genus/family).",
            "Query the local SRA virus–host or taxon-summary table.",
            "Return matching runs/hosts and the SRA page link.",
        ],
        [
            "解析病毒名与分类层级（种/属/科）。",
            "查询本地 SRA 病毒-宿主或分类汇总表。",
            "返回匹配 runs/宿主与 SRA 页面链接。",
        ],
    ),
    "knowledge_query": (
        [
            "Send the question to the local knowledge base.",
            "Return a short answer excerpt and the citation count.",
        ],
        [
            "把问题发送到本地知识库。",
            "返回简短答案摘要与引用数量。",
        ],
    ),
    "research": (
        [
            "Query the local knowledge base for evidence (citations).",
            "If needed, look up the species in the local primer database.",
            "If needed, request web evidence from the knowledge service.",
            "Run a deterministic sufficiency check on the evidence ledger.",
            "Assemble a cited Markdown answer from confirmed evidence only.",
        ],
        [
            "检索本地知识库，收集带引用的证据。",
            "如有需要，在本地引物数据库中查询该物种。",
            "如有需要，向知识服务请求网页证据。",
            "在证据台账上执行确定性充分性检查。",
            "仅依据已确认证据，组装带引用的 Markdown 答案。",
        ],
    ),
    "temporal_signal": (
        [
            "Check the vgv job id and that TreeTime dating is done.",
            "Call the fixed Evolution API temporal stage (EvoTempo Mantel + RTT).",
            "Return r/p, R²/clock rate and result download links.",
        ],
        [
            "校验 vgv 任务 ID 及 TreeTime 定年结果是否就绪。",
            "调用固定 Evolution API 时间信号阶段（EvoTempo Mantel + RTT）。",
            "返回 r/p、R²/分子钟速率与结果下载链接。",
        ],
    ),
    "tdrp_analysis": (
        [
            "Check the vgv job id and that TreeTime dating is done.",
            "Call the fixed Evolution API temporal stage (DeepPoW Mode A).",
            "Return mu0/mu_infty/k, Delta AIC/BIC, robustness and traffic-light status.",
        ],
        [
            "校验 vgv 任务 ID 及 TreeTime 定年结果是否就绪。",
            "调用固定 Evolution API 时间/TDRP 阶段（DeepPoW Mode A）。",
            "返回 μ0/μ∞/k、ΔAIC/BIC、稳健性与红黄绿状态。",
        ],
    ),
    "unsupported": (
        [],
        [],
    ),
}


def _truncate_query(value: str) -> Tuple[str, bool]:
    q = (value or "").strip()
    if len(q) > MAX_QUERY_CHARS:
        return q[:MAX_QUERY_CHARS], True
    return q, False


_DATASET_HOSTS = {
    'arabidopsis': 'Arabidopsis thaliana', 'thale cress': 'Arabidopsis thaliana', '拟南芥': 'Arabidopsis thaliana',
    'tomato': 'Solanum lycopersicum', '番茄': 'Solanum lycopersicum', '西红柿': 'Solanum lycopersicum',
    'pepper': 'Capsicum annuum', '辣椒': 'Capsicum annuum',
    'cucumber': 'Cucumis sativus', '黄瓜': 'Cucumis sativus',
    'melon': 'Cucumis melo', '甜瓜': 'Cucumis melo',
    'watermelon': 'Citrullus lanatus', '西瓜': 'Citrullus lanatus',
    'tobacco': 'Nicotiana tabacum', '烟草': 'Nicotiana tabacum',
    'rice': 'Oryza sativa', '水稻': 'Oryza sativa',
    'maize': 'Zea mays', 'corn': 'Zea mays', '玉米': 'Zea mays',
    'wheat': 'Triticum aestivum', '小麦': 'Triticum aestivum',
    'potato': 'Solanum tuberosum', '马铃薯': 'Solanum tuberosum',
    'soybean': 'Glycine max', '大豆': 'Glycine max',
    'grape': 'Vitis vinifera', '葡萄': 'Vitis vinifera',
    'citrus': 'Citrus', '柑橘': 'Citrus',
    'cotton': 'Gossypium', '棉花': 'Gossypium',
}


def extract_dataset_host(message: str) -> str:
    text = (message or '').lower()
    for alias, host in _DATASET_HOSTS.items():
        if any('一' <= ch <= '鿿' for ch in alias):
            if alias in text:
                return host
        elif re.search(r'(?<![a-z])' + re.escape(alias) + r'(?![a-z])', text):
            return host
    return ""


def _build_plan(message: str, context: str, cfg: Dict[str, Any],
                page_url: str = "") -> Dict[str, Any]:
    page_species = _page_species(page_url) if page_url else ""
    task_type = route_intent(message, bool(page_species))
    species = extract_species(message) if task_type == "species_lookup" else ""
    fasta = extract_fasta(message) if task_type in (
        "primer_design", "classify_contigs", "taxablast", "evolution") else ""
    if fasta and len(fasta.encode("utf-8")) > cfg["max_fasta"]:
        raise AgentInputError(
            "FASTA in the message exceeds PVDB_AGENT_MAX_FASTA (%d bytes)" % cfg["max_fasta"]
        )

    title_en, title_zh = _TASK_TITLES[task_type]
    steps_en, steps_zh = _TASK_STEPS[task_type]
    notes_en: List[str] = []
    notes_zh: List[str] = []

    if context:
        notes_en.append("Page context: %s." % context[:64])
        notes_zh.append("页面上下文：%s。" % context[:64])

    params: Dict[str, Any] = {}
    public_params: Dict[str, Any] = {}

    if task_type == "species_lookup":
        onekp_virus, onekp_host = extract_onekp_pair(message)
        if onekp_virus:
            species = _clean_species(onekp_virus)
        params = {"query": message, "species": species, "host": onekp_host}
        public_params = {"query": message[:300], "species": species, "host": onekp_host}
        notes_en.append(
            "Queries the local primer database plus the local structured species "
            "profile (taxonomy, hosts, vectors, structures) and the OneKP "
            "association layer when a virus–host pair is present."
        )
        notes_zh.append(
            "查询本地引物数据库与本地结构化物种档案（分类、宿主、介体、结构）；"
            "若问题包含病毒—宿主对，也会查询 OneKP 关联层。"
        )
        if not species:
            notes_en.append("No species name was detected; the run will return database overview statistics.")
            notes_zh.append("未识别到物种名；运行后将返回数据库概览统计。")

    elif task_type == "find_virus":
        found = extract_find_params(message)
        params = {"query": message, **found}
        public_params = {
            "query": message[:300],
            "family": found["family"],
            "vector": found["vector"],
            "require_structure": found["require_structure"],
        }
        notes_en.append(
            "Searches the local virus–vector–host table, then checks the local "
            "structure index. Read-only; no network."
        )
        notes_zh.append(
            "先检索本地病毒—媒介—宿主表，再检查本地结构索引；只读、不联网。"
        )

    elif task_type == "dataset_export":
        species = extract_species(message)
        ym = re.search(r"\b(19|20)\d{2}\b", message)
        year = ym.group(0) if ym else ""
        host_text = message
        if species:
            host_text = re.sub(re.escape(species), " ", host_text, flags=re.IGNORECASE)
        host = extract_dataset_host(host_text)
        params = {"query": message, "species": species, "host": host,
                  "country": "", "year": year}
        public_params = {"query": message[:300], "species": species,
                         "host": host, "year": year}
        notes_en.append(
            "Read-only: filters the curated reference table and streams FASTA/TSV "
            "downloads; no network and no modification."
        )
        notes_zh.append(
            "只读：筛选精选参考表并流式导出 FASTA/TSV；不联网、不修改任何数据。"
        )
        if not species and not host and not year:
            notes_en.append("No filters detected; the export covers the full reference set.")
            notes_zh.append("未识别到筛选条件；导出将覆盖全部参考集。")

    elif task_type == "primer_design":
        params = {"species": species, "mode": "PCR", "sequence": fasta}
        public_params = {"species": species, "mode": "PCR"}
        notes_en.append(
            "Provide a FASTA/sequence at run time if none was included in the message. "
            "Nothing is submitted until you press Run."
        )
        notes_zh.append(
            "若消息中没有 FASTA，可在运行时粘贴序列。按下“运行”前不会提交任何内容。"
        )
        if fasta:
            notes_en.append("FASTA detected in the message (%d bytes)." % len(fasta.encode("utf-8")))
            notes_zh.append("消息中检测到 FASTA（%d 字节）。" % len(fasta.encode("utf-8")))

    elif task_type == "classify_contigs":
        params = {"sequence": fasta, "input_name": "agent_contigs.fasta"}
        public_params = {"input_name": "agent_contigs.fasta"}
        notes_en.append(
            "Provide FASTA contigs at run time if none was included in the message. "
            "Nothing is submitted until you press Run."
        )
        notes_zh.append(
            "若消息中没有 contigs，可在运行时粘贴 FASTA。按下“运行”前不会提交任何内容。"
        )
        if fasta:
            notes_en.append("FASTA detected in the message (%d bytes)." % len(fasta.encode("utf-8")))
            notes_zh.append("消息中检测到 FASTA（%d 字节）。" % len(fasta.encode("utf-8")))

    elif task_type == "taxablast":
        blast_task = detect_blast_task(message)
        params = {"sequence": fasta, "blast_task": blast_task,
                  "max_target_seqs": 25}
        public_params = {"blast_task": blast_task, "max_target_seqs": 25}
        notes_en.append(
            "Submits the FASTA to the local ICTV TaxaBLAST service "
            "(1,000+ records, %s) and returns a trackable job id. "
            "Nothing is submitted until you press Run." % blast_task)
        notes_zh.append(
            "把 FASTA 提交到本地 ICTV TaxaBLAST 服务（%s），返回可跟踪的任务 ID；"
            "按下“运行”前不会提交任何内容。" % blast_task)
        if fasta:
            notes_en.append("FASTA detected in the message (%d bytes)." % len(fasta.encode("utf-8")))
            notes_zh.append("消息中检测到 FASTA（%d 字节）。" % len(fasta.encode("utf-8")))
        else:
            notes_en.append("Paste a FASTA at run time; the service needs at least one sequence.")
            notes_zh.append("运行时粘贴 FASTA；服务至少需要一条序列。")

    elif task_type == "evolution":
        accessions = extract_accessions(message)
        params = {"accessions": ",".join(accessions), "sequence": fasta,
                  "treetime": True,
                  "title": "Agent TreeTime job"}
        public_params = {"accessions": ",".join(accessions[:12]),
                         "accessions_count": len(accessions),
                         "treetime": True}
        notes_en.append(
            "Submits 3–50 accessions (or a FASTA) to the local MAFFT + FastTree + "
            "TreeTime service. The result includes a dated tree, RTT and "
            "migration map; nothing is submitted until you press Run.")
        notes_zh.append(
            "把 3–50 个 accession（或 FASTA）提交到本地 MAFFT + FastTree + TreeTime "
            "服务，返回年代树、RTT 与迁移地图；按下“运行”前不会提交任何内容。")
        if accessions:
            notes_en.append("%d accession(s) detected." % len(accessions))
            notes_zh.append("检测到 %d 个 accession。" % len(accessions))
        elif not fasta:
            notes_en.append("Include at least 3 accessions (e.g. 'accessions: NC_001, MW123...').")
            notes_zh.append("请至少提供 3 个 accession（如“accessions: NC_001, MW123...”）。")

    elif task_type in ("temporal_signal", "tdrp_analysis"):
        m = re.search(r"\b(vgv_[0-9]{8}_[0-9]{6}_(?:[0-9a-f]{32}|[0-9a-f]{8}))\b", message)
        job_id = m.group(1) if m else ""
        params = {"job_id": job_id}
        public_params = {"job_id": job_id}
        if task_type == "temporal_signal":
            notes_en.append(
                "Runs EvoTempo Mantel test + root-to-tip regression on an existing "
                "Evolution Analysis job that already has TreeTime dating done. "
                "Server-side R; no BEAST required. Read/write stays inside the job.")
            notes_zh.append(
                "在已有进化分析任务上运行 EvoTempo Mantel 检验与根到叶回归"
                "（需已完成 TreeTime 定年）；服务端 R，无需 BEAST。")
        else:
            notes_en.append(
                "Runs DeepPoW Mode A TDRP diagnostics on an existing Evolution "
                "Analysis job using TreeTime branch rates; BEAST relaxed-clock "
                "rates are preferred for definitive inference.")
            notes_zh.append(
                "在已有进化分析任务上运行 DeepPoW Mode A（TDRP 诊断），使用 "
                "TreeTime 分支速率；确定性结论建议使用 BEAST 松弛钟速率。")
        if not job_id:
            notes_en.append("No vgv_ job id detected; include the job id "
                            "(vgv_YYYYMMDD_HHMMSS_xxxxxxxx).")
            notes_zh.append("未识别到 vgv_ 任务 ID；请附上任务 ID"
                            "（vgv_YYYYMMDD_HHMMSS_xxxxxxxx）。")

    elif task_type == "virus_profile":
        species = _resolve_species_name(message) or _page_species(page_url)
        params = {"query": message, "species": species}
        public_params = {"query": message[:300], "species": species}
        notes_en.append(
            "Reads the local 2026-12 virus profile: AI Summary availability, "
            "disease links, quarantine rows, official outbreaks and control "
            "strategies. Read-only; no network.")
        notes_zh.append(
            "读取本地 2026-12 病毒档案：AI 综述可用性、关联病害、检疫记录、"
            "官方疫情与防控策略；只读、不联网。")
        if not species:
            notes_en.append("No species detected; include a virus name (common name, ICTV or acronym).")
            notes_zh.append("未识别到物种；请提供病毒名（常用名、ICTV 名或缩写）。")

    elif task_type == "surveillance_query":
        species = _resolve_species_name(message) or _page_species(page_url)
        params = {"query": message, "species": species, "country": "", "limit": 10}
        public_params = {"query": message[:300], "species": species, "limit": 10}
        notes_en.append(
            "Filters the local official-outbreak table and quarantine-status "
            "table (virus × jurisdiction). Read-only; no network.")
        notes_zh.append(
            "筛选本地官方疫情事件表与检疫状态表（病毒 × 辖区）；只读、不联网。")
        if not species:
            notes_en.append("No virus detected; the query text is used to filter titles and countries.")
            notes_zh.append("未识别到病毒名；将用查询文本过滤标题与国家。")

    elif task_type == "explore_query":
        dim = detect_explore_dimension(message)
        params = {"dimension": dim, "query": message, "limit": 10}
        public_params = {"dimension": dim or "overview", "limit": 10}
        notes_en.append(
            "Queries the local 11-dimension Explore index (taxonomy, structure, "
            "molecular type, time, country, host, symptom, vector, transmission, "
            "control, quarantine) and returns top aggregates. Read-only; no network.")
        notes_zh.append(
            "查询本地 11 维 Explore 索引（科属、节段、分子类型、时间、国家、宿主、症状、"
            "媒介、传播、管控、检疫），返回 Top 汇总；只读、不联网。")
        if not dim:
            notes_en.append("No single dimension detected; an overview of all dimensions is returned.")
            notes_zh.append("未识别到单一维度；将返回全部维度概览。")

    elif task_type == "job_status":
        job_id, service = extract_job_status_params(message)
        params = {"job_id": job_id, "service": service}
        public_params = {"job_id": job_id, "service": service or "auto"}
        notes_en.append(
            "Reads the fixed local job-status endpoint (TaxaBLAST :5031, "
            "evolution :8072, docking :8700). Read-only; no job is created.")
        notes_zh.append(
            "读取本地固定任务状态接口（TaxaBLAST :5031、进化 :8072、对接 :8700）；"
            "只读，不创建新任务。")
        if not job_id:
            notes_en.append("No job id detected; include the id shown after submission.")
            notes_zh.append("未识别到任务 ID；请附上提交后返回的 ID。")

    elif task_type == "sra_query":
        species = _resolve_species_name(message) or _page_species(page_url)
        rank = "species"
        if re.search(r"\bfamily\b|科", message, re.IGNORECASE):
            rank = "family"
        elif re.search(r"\bgenus\b|属", message, re.IGNORECASE):
            rank = "genus"
        side = ""
        if re.search(r"\bplant\b|宿主|植物", message, re.IGNORECASE):
            side = "plant"
        elif re.search(r"\binsect\b|媒介|昆虫", message, re.IGNORECASE):
            side = "insect"
        params = {"query": message, "species": species, "rank": rank,
                  "side": side, "limit": 10}
        public_params = {"species": species, "rank": rank,
                         "side": side or "virus", "limit": 10}
        notes_en.append(
            "Queries the local SRA surveillance SQLite tables (virus–host runs, "
            "plant/insect taxon summaries). Read-only; no SRA download is started.")
        notes_zh.append(
            "查询本地 SRA 监测 SQLite 表（病毒-宿主 runs、植物/昆虫分类汇总）；"
            "只读，不启动 SRA 下载。")
        if not species:
            notes_en.append("No virus detected; the query text is used as a name filter.")
            notes_zh.append("未识别到病毒名；将用查询文本作为名称过滤。")

    elif task_type == "docking_catalog":
        low = message.lower()
        kind = "ligands" if ("ligand" in low or "配体" in message) else "receptors"
        params = {"query": message, "kind": kind, "limit": 10}
        public_params = {"kind": kind, "limit": 10}
        notes_en.append(
            "Searches the local docking catalog (%s) on :8700; read-only, "
            "no docking job is started." % kind)
        notes_zh.append(
            "检索本地对接目录（%s，:8700）；只读，不启动对接任务。" % kind)
        if not extract_species(message) and not re.search(r"[A-Za-z0-9]{4,}", message):
            notes_en.append("Include a receptor/ligand name or accession to narrow the catalog.")
            notes_zh.append("请提供受体/配体名称或 accession 以缩小目录范围。")

    elif task_type == "knowledge_query":
        query, truncated = _truncate_query(message)
        params = {"query": query, "top_k": 5}
        public_params = {"query": query[:300], "top_k": 5}
        if truncated:
            notes_en.append("The question was truncated to %d characters for the knowledge API." % MAX_QUERY_CHARS)
            notes_zh.append("问题已截断为 %d 个字符后发送给知识库。" % MAX_QUERY_CHARS)
        notes_en.append(
            "The knowledge API needs a server-side LLM key; if it is not configured the "
            "run returns an error and the chat assistant remains the fallback."
        )
        notes_zh.append(
            "知识库 API 需要服务器端 LLM 密钥；若未配置，运行会报错，可改用聊天助手。"
        )

    elif task_type == "research":
        # Accept the explicit MCP/assistant command form "research: <topic>"
        # without carrying the prefix into the report title.
        query = re.sub(r"^\s*research\s*:\s*", "", message, flags=re.IGNORECASE)
        query, truncated = _truncate_query(query)
        params = {"query": query, "include_web": True, "max_steps": 5}
        public_params = {"query": query[:300], "include_web": True, "max_steps": 5}
        notes_en.append(
            "This is a bounded, read-only research run: up to 5 steps querying the "
            "local knowledge base, the local primer database and (optionally) web "
            "evidence. No LLM writes the answer and no arbitrary URL or tool is used."
        )
        notes_zh.append(
            "这是一次受限的只读研究：最多 5 步，依次查询本地知识库、本地引物数据库"
            "（可选）网页证据。答案不经由 LLM 生成，也不会调用任意 URL 或工具。"
        )
        notes_en.append(
            "If the evidence is sufficient the answer cites [K*]/[D*]/[W*] records; "
            "otherwise the run stops with \"insufficient evidence\" and states what is "
            "missing instead of inventing an answer."
        )
        notes_zh.append(
            "证据充分时答案会标注 [K*]/[D*]/[W*] 引用；否则运行会以“证据不足”结束，"
            "说明缺少什么，而不会编造答案。"
        )
        if truncated:
            notes_en.append("The query was truncated to %d characters." % MAX_QUERY_CHARS)
            notes_zh.append("问题已截断为 %d 个字符。" % MAX_QUERY_CHARS)

    else:  # unsupported
        message_text_en = (
            "This request does not map to an allow-listed tool. Please ask it in the "
            "normal chat mode (/api/chat), which can answer freely without executing tools."
        )
        message_text_zh = (
            "该请求没有匹配的受控工具。请在普通聊天模式（/api/chat）中提问，"
            "聊天助手可直接回答而不会执行任何工具。"
        )
        notes_en.append(message_text_en)
        notes_zh.append(message_text_zh)

    plan_id = uuid.uuid4().hex
    now = time.time()
    ttl = float(cfg["plan_ttl"])
    requires_confirmation = task_type != "unsupported"

    plan = {
        "plan_id": plan_id,
        "task_type": task_type,
        "title": title_en,
        "title_zh": title_zh,
        "steps": list(steps_en),
        "steps_zh": list(steps_zh),
        "params": public_params,
        "requires_confirmation": requires_confirmation,
        "notes": " ".join(notes_en),
        "notes_zh": "".join(notes_zh),
        "prompt_sha256": PROMPT_SHA256,
        "planner_version": PLANNER_VERSION,
        "created_at": _iso_from_epoch(now),
        "expires_at": _iso_from_epoch(now + ttl) if requires_confirmation else None,
        "has_sequence": bool(params.get("sequence")),
        "sequence_length": len(params.get("sequence") or ""),
    }
    if task_type == "unsupported":
        plan["message"] = notes_en[-1]
        plan["message_zh"] = notes_zh[-1]

    internal = {
        "public": plan,
        "params": params,
        "_created_epoch": now,
        "_expires_epoch": now + ttl,
        "_consumed": False,
        "request_id": None,
    }
    return internal


# ---------------------------------------------------------------------------
# Executors (allow-listed tools only)
# ---------------------------------------------------------------------------

class AgentInputError(ValueError):
    """Bad or missing user-supplied parameters (HTTP 400)."""


class AgentUpstreamError(RuntimeError):
    """An allow-listed local service failed (HTTP 502)."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


def _prepare_fasta(sequence: str, cfg: Dict[str, Any]) -> bytes:
    seq = (sequence or "").strip()
    if not seq:
        raise AgentInputError("A FASTA or sequence is required for this task.")
    if not seq.lstrip().startswith(">"):
        seq = ">agent_input\n" + seq
    payload = seq.encode("utf-8", errors="ignore")
    if len(payload) > cfg["max_fasta"]:
        raise AgentInputError(
            "FASTA exceeds PVDB_AGENT_MAX_FASTA (%d bytes)." % cfg["max_fasta"]
        )
    body = "\n".join(line for line in seq.splitlines() if not line.startswith(">"))
    if not re.search(r"[A-Za-z]", body):
        raise AgentInputError("FASTA contains no sequence letters.")
    return payload


def _like_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _read_only_connect(db_path: Path) -> sqlite3.Connection:
    uri = db_path.resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    return conn


def _format_species_answer(result: Dict[str, Any]) -> str:
    """Human-readable summary used by the agent UI and the benchmark."""
    profile = result.get("profile") if isinstance(result.get("profile"), dict) else {}
    lines: List[str] = []
    if profile.get("matched"):
        try:
            from species_profile import summary_lines
            lines.extend(summary_lines(profile))
        except Exception:
            pass
    matches = result.get("matches") if isinstance(result.get("matches"), list) else []
    for match in matches[:3]:
        if not isinstance(match, dict):
            continue
        counts = match.get("primer_counts") if isinstance(match.get("primer_counts"), dict) else {}
        recs = match.get("recommendation_counts") if isinstance(match.get("recommendation_counts"), dict) else {}
        total = sum(int(v) for v in counts.values() if isinstance(v, int) and not isinstance(v, bool))
        rec_total = sum(int(v) for v in recs.values() if isinstance(v, int) and not isinstance(v, bool))
        lines.append(
            "%s: %d primer record(s), %d validation record(s)."
            % (match.get("species") or "match", total, rec_total)
        )
    onekp = result.get("onekp") if isinstance(result.get("onekp"), dict) else {}
    if onekp.get("matched"):
        try:
            from onekp_profile import summary_line
            line = summary_line(onekp)
            if line:
                lines.append(line)
        except Exception:
            pass
    if not lines:
        lines.append(str(result.get("message") or "No species matched."))
    return "\n".join(lines)


def _run_find_virus(cfg: Dict[str, Any], params: Dict[str, Any]) -> Dict[str, Any]:
    """Find viruses by family/vector and optional structure requirement."""
    query = str(params.get("query") or "").strip()
    found = extract_find_params(query)
    family = str(params.get("family") or found.get("family") or "").strip()
    vector = str(params.get("vector") or found.get("vector") or "").strip()
    require_structure = params.get("require_structure")
    if not isinstance(require_structure, bool):
        require_structure = bool(found.get("require_structure", True))
    try:
        from species_profile import find_viruses
        candidates = find_viruses(
            family=family,
            vector=vector,
            require_structure=require_structure,
            limit=5,
        )
    except Exception as exc:
        return {
            "available": False,
            "reason": "structured profile unavailable: %s" % _safe_error(exc),
            "family": family,
            "vector": vector,
            "candidates": [],
            "answer": "The structured virus table is not available.",
        }
    lines: List[str] = []
    for item in candidates:
        st = item.get("structures") or {}
        lines.append(
            "%s (family %s; vector %s; structures total %s)."
            % (
                item.get("virus"),
                item.get("family") or family or "unknown",
                item.get("vector") or vector or "unknown",
                st.get("total", 0),
            )
        )
    if not lines:
        lines.append(
            "No virus matched family %s, vector %s%s."
            % (family or "any", vector or "any",
               " with a structure record" if require_structure else "")
        )
    return {
        "available": True,
        "family": family,
        "vector": vector,
        "require_structure": require_structure,
        "candidates": candidates,
        "answer": "\n".join(lines),
    }


def _run_species_lookup(cfg: Dict[str, Any], params: Dict[str, Any]) -> Dict[str, Any]:
    db_path: Path = cfg["primer_db"]
    query = str(params.get("query") or "")
    species = str(params.get("species") or "").strip() or _resolve_species_name(query)
    species = _clean_species(species)
    onekp_virus, onekp_host = extract_onekp_pair(query)
    if not species and onekp_virus:
        species = _clean_species(onekp_virus)
    host = str(params.get("host") or onekp_host or "").strip()
    onekp: Dict[str, Any] = {}
    if species and (host or re.search(r"\bonekp\b|association", query, re.IGNORECASE)):
        try:
            from onekp_profile import lookup as onekp_lookup
            onekp = onekp_lookup(species, host)
        except Exception:
            onekp = {}
    pointer = "/primers/search"
    if species:
        pointer += "?q=" + quote(species, safe="")

    # Structured profile from the platform's own reference / vector / structure
    # tables.  This keeps taxonomy, host and structure questions answerable even
    # when the primer database has no row for the species.
    profile: Dict[str, Any] = {}
    profile_error = None
    if species:
        try:
            from species_profile import get_profile
            profile = get_profile(species)
        except Exception as exc:  # never let the profile break the primer lookup
            profile_error = _safe_error(exc)
            profile = {"available": False, "matched": False, "query": species}

    if not db_path.is_file():
        return {
            "available": False,
            "reason": "primer database not found",
            "pointer": pointer,
            "message": (
                "The local primer database is not available; the structured species "
                "profile is returned instead."
                if profile.get("matched")
                else "The local primer database is not available; use the primer search page."
            ),
            "profile": profile,
            "profile_error": profile_error,
            "onekp": onekp,
        }

    try:
        conn = _read_only_connect(db_path)
    except sqlite3.Error as exc:
        return {
            "available": False,
            "reason": "primer database unreadable: %s" % _safe_error(exc),
            "pointer": pointer,
            "profile": profile,
            "profile_error": profile_error,
            "onekp": onekp,
        }

    try:
        tables = {
            str(row[0])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        if "taxonomy" not in tables:
            return {
                "available": False,
                "reason": "taxonomy table missing",
                "pointer": pointer,
                "profile": profile,
                "profile_error": profile_error,
                "onekp": onekp,
            }

        result: Dict[str, Any] = {
            "available": True,
            "database": str(db_path),
            "profile": profile,
            "profile_error": profile_error,
            "onekp": onekp,
        }

        if species:
            escaped = _like_escape(species)
            rows = conn.execute(
                "SELECT species_name, genus, family, genome_length FROM taxonomy "
                "WHERE species_name = ? OR species_name LIKE ? ESCAPE '\\' "
                "ORDER BY CASE WHEN species_name = ? THEN 0 ELSE 1 END, species_name LIMIT 10",
                (species, "%" + escaped + "%", species),
            ).fetchall()
            matches: List[Dict[str, Any]] = []
            for row in rows[:10]:
                name = str(row["species_name"])
                primer_counts: Dict[str, int] = {}
                rec_counts: Dict[str, int] = {}
                if "primers" in tables:
                    primer_counts = {
                        str(r[0]): int(r[1])
                        for r in conn.execute(
                            "SELECT primer_type, COUNT(*) FROM primers "
                            "WHERE species_name = ? GROUP BY primer_type",
                            (name,),
                        ).fetchall()
                    }
                if "validation" in tables:
                    rec_counts = {
                        str(r[0]): int(r[1])
                        for r in conn.execute(
                            "SELECT v.recommendation, COUNT(*) FROM validation v "
                            "JOIN primers p USING(primer_id) "
                            "WHERE p.species_name = ? GROUP BY v.recommendation",
                            (name,),
                        ).fetchall()
                    }
                matches.append(
                    {
                        "species": name,
                        "genus": str(row["genus"] or ""),
                        "family": str(row["family"] or ""),
                        "genome_length": int(row["genome_length"] or 0),
                        "primer_counts": primer_counts,
                        "recommendation_counts": rec_counts,
                        "url": "/primers/species/" + quote(name, safe=""),
                    }
                )
            result["query_species"] = species
            result["matches"] = matches
            result["pointer"] = pointer
            if not matches:
                result["message"] = (
                    "No primer records matched; the structured species profile "
                    "(taxonomy / hosts / vectors / structures) is included."
                    if profile.get("matched")
                    else "No species matched the local primer database."
                )
            result["answer"] = _format_species_answer(result)
            return result

        stats: Dict[str, Any] = {}
        stats["species"] = int(conn.execute("SELECT COUNT(*) FROM taxonomy").fetchone()[0])
        if "primers" in tables:
            stats["primers"] = int(conn.execute("SELECT COUNT(*) FROM primers").fetchone()[0])
            stats["primer_types"] = {
                str(r[0]): int(r[1])
                for r in conn.execute(
                    "SELECT primer_type, COUNT(*) FROM primers GROUP BY primer_type"
                ).fetchall()
            }
        if "validation" in tables:
            stats["recommendations"] = {
                str(r[0]): int(r[1])
                for r in conn.execute(
                    "SELECT recommendation, COUNT(*) FROM validation GROUP BY recommendation"
                ).fetchall()
            }
        stats["families"] = int(
            conn.execute(
                "SELECT COUNT(DISTINCT family) FROM taxonomy WHERE family != ''"
            ).fetchone()[0]
        )
        result["stats"] = stats
        result["pointer"] = "/primers/search"
        result["answer"] = (
            "The local primer database indexes %s species, %s primer records and %s families."
            % (stats.get("species", 0), stats.get("primers", 0), stats.get("families", 0))
        )
        return result
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _upstream_json(resp) -> Dict[str, Any]:
    try:
        data = resp.json()
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _run_primer_design(cfg: Dict[str, Any], params: Dict[str, Any]) -> Dict[str, Any]:
    if requests is None:
        raise AgentUpstreamError("python-requests is not installed on the server.")
    sequence = params.get("sequence") or params.get("fasta") or ""
    fasta_bytes = _prepare_fasta(sequence, cfg)
    species = _clean_species(str(params.get("species") or "")) or "agent_input"
    try:
        resp = requests.post(
            PRIMER_DESIGN_URL,
            files={"fasta": ("agent_input.fasta", fasta_bytes, "text/plain")},
            data={
                "species_name": species,
                "mode": "PCR",
                "num_pairs": "5",
                "prod_min": "250",
                "prod_max": "1000",
            },
            timeout=HTTP_TIMEOUT,
        )
    except Exception as exc:
        raise AgentUpstreamError("primer design service unreachable: %s" % _safe_error(exc))
    data = _upstream_json(resp)
    job_id = str(data.get("job_id") or "").strip()
    if resp.status_code != 200 or not job_id:
        detail = _safe_error(data.get("error") or resp.text, 200)
        raise AgentUpstreamError(
            "primer design service returned HTTP %s: %s" % (resp.status_code, detail)
        )
    status = str(data.get("status") or "submitted")
    return {
        "job_id": job_id,
        "status": status,
        "links": {
            "page": "/primers/",
            "status": "/api/design/status/" + quote(job_id, safe=""),
            "results": "/api/design/results/" + quote(job_id, safe="") + "?format=json",
            "fasta": "/api/design/results/" + quote(job_id, safe="") + "?format=fasta",
        },
    }


def _run_classify_contigs(cfg: Dict[str, Any], params: Dict[str, Any]) -> Dict[str, Any]:
    if requests is None:
        raise AgentUpstreamError("python-requests is not installed on the server.")
    sequence = params.get("sequence") or params.get("fasta") or ""
    fasta_bytes = _prepare_fasta(sequence, cfg)
    try:
        resp = requests.post(
            IDENTIFY_URL,
            files={"file": ("agent_contigs.fasta", fasta_bytes, "text/plain")},
            timeout=HTTP_TIMEOUT,
        )
    except Exception as exc:
        raise AgentUpstreamError("identify service unreachable: %s" % _safe_error(exc))
    data = _upstream_json(resp)
    job_id = str(data.get("job_id") or "").strip()
    if resp.status_code != 200 or not job_id:
        detail = _safe_error(data.get("error") or resp.text, 200)
        raise AgentUpstreamError(
            "identify service returned HTTP %s: %s" % (resp.status_code, detail)
        )
    return {
        "job_id": job_id,
        "status": str(data.get("status") or "queued"),
        "tools": data.get("tool"),
        "links": {
            "page": "/identify/",
            "status": "/identify/status/" + quote(job_id, safe=""),
        },
    }


_LOCAL_JSON_CACHE: Dict[str, Tuple[float, Any]] = {}


def _pipeline_file(rel: str) -> Optional[Path]:
    for base in (Path(__file__).resolve().parent.parent.parent.parent,
                 Path("/opt/plant_virus_db/plant_virus_db_pipeline")):
        p = base / rel
        if p.exists():
            return p
    return None


def _load_local_json(rel: str) -> Any:
    """mtime-cached read of a local pipeline JSON (no network)."""
    p = _pipeline_file(rel)
    if p is None:
        raise AgentUpstreamError("local dataset missing: %s" % rel, 503)
    try:
        mtime = p.stat().st_mtime
    except OSError as exc:
        raise AgentUpstreamError("local dataset unreadable: %s" % _safe_error(exc), 503)
    hit = _LOCAL_JSON_CACHE.get(str(p))
    if hit and hit[0] == mtime:
        return hit[1]
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        raise AgentUpstreamError("local dataset parse failed: %s" % _safe_error(exc), 503)
    if len(_LOCAL_JSON_CACHE) > 24:
        _LOCAL_JSON_CACHE.clear()
    _LOCAL_JSON_CACHE[str(p)] = (mtime, data)
    return data


def _http_json(method: str, url: str, **kwargs) -> Any:
    if requests is None:
        raise AgentUpstreamError("python-requests is not installed on the server.")
    try:
        resp = requests.request(method, url, timeout=kwargs.pop("timeout", HTTP_TIMEOUT), **kwargs)
    except Exception as exc:
        raise AgentUpstreamError("upstream service unreachable: %s" % _safe_error(exc))
    try:
        data = resp.json()
    except Exception:
        data = None
    if resp.status_code >= 400:
        detail = ""
        if isinstance(data, dict):
            detail = str(data.get("error") or data.get("detail") or "")
        raise AgentUpstreamError(
            "upstream service returned HTTP %s: %s"
            % (resp.status_code, _safe_error(detail or resp.text, 200)),
            resp.status_code if resp.status_code in (400, 429, 503) else 502,
        )
    return data


def _run_taxablast(cfg: Dict[str, Any], params: Dict[str, Any]) -> Dict[str, Any]:
    sequence = params.get("sequence") or params.get("fasta") or ""
    fasta_bytes = _prepare_fasta(sequence, cfg)
    task = str(params.get("blast_task") or "blastn").strip().lower()
    if task not in _BLAST_TASKS:
        raise AgentInputError("blast_task must be one of: " + ", ".join(_BLAST_TASKS))
    try:
        max_target = int(params.get("max_target_seqs") or 25)
    except (TypeError, ValueError):
        max_target = 25
    max_target = max(1, min(500, max_target))
    data = _http_json(
        "POST", TAXABLAST_SUBMIT_URL,
        files={"files": ("agent_query.fasta", fasta_bytes, "text/plain")},
        data={"task": task, "max_target_seqs": str(max_target),
              "max_hsps": "25", "name": "Agent TaxaBLAST"},
        timeout=30,
    )
    job = (data or {}).get("job") or {}
    job_id = str(job.get("id") or (data or {}).get("job_id") or "").strip()
    if not job_id:
        raise AgentUpstreamError("TaxaBLAST returned no job id")
    return {
        "job_id": job_id,
        "status": str(job.get("status") or "queued"),
        "blast_task": task,
        "sequence_count": job.get("sequence_count"),
        "links": {
            "page": "/taxablast/?job=" + quote(job_id, safe=""),
            "status": "/taxablast/api/jobs/" + quote(job_id, safe=""),
            "download": "/taxablast/api/jobs/" + quote(job_id, safe="") + "/download.zip",
        },
    }


def _run_evolution(cfg: Dict[str, Any], params: Dict[str, Any]) -> Dict[str, Any]:
    accessions_raw = str(params.get("accessions") or "").strip()
    accessions = [a.strip() for a in re.split(r"[\s,;]+", accessions_raw) if a.strip()]
    fasta = str(params.get("sequence") or params.get("fasta") or "").strip()
    if not accessions and not fasta:
        raise AgentInputError("Provide 3–50 accessions or a FASTA.")
    if accessions:
        if len(accessions) < 3:
            raise AgentInputError("At least 3 accessions are required.")
        if len(accessions) > 50:
            raise AgentInputError("At most 50 accessions are allowed.")
        for acc in accessions:
            if not re.fullmatch(r"[A-Za-z0-9_.\-]{3,40}", acc):
                raise AgentInputError("Invalid accession: %s" % acc[:40])
    payload: Dict[str, Any] = {
        "treetime": bool(params.get("treetime", True)),
        "title": str(params.get("title") or "Agent TreeTime job")[:120],
    }
    if fasta:
        payload["fasta"] = fasta
    else:
        payload["accessions"] = accessions
    data = _http_json("POST", EVOLUTION_SUBMIT_URL, json=payload, timeout=30)
    job_id = str((data or {}).get("job_id") or "").strip()
    if not job_id:
        raise AgentUpstreamError("evolution service returned no job id")
    return {
        "job_id": job_id,
        "status": str((data or {}).get("status") or "queued"),
        "accessions_count": len(accessions) if accessions else None,
        "treetime": payload["treetime"],
        "links": {
            "page": "/tools/evolution/?jobID=" + quote(job_id, safe=""),
            "status": "/tools/evolution/api/jobs/" + quote(job_id, safe=""),
        },
    }


def _run_virus_profile(cfg: Dict[str, Any], params: Dict[str, Any]) -> Dict[str, Any]:
    query = str(params.get("query") or "")
    species = _clean_species(str(params.get("species") or "")) or _resolve_species_name(query)
    if not species:
        raise AgentInputError("A virus name is required (common name, ICTV name or acronym).")
    try:
        import species_profile
        profile = species_profile.get_profile(species) or {}
        bundle = profile.get("bundle") or species_profile.virus_bundle(species) or {}
    except Exception as exc:
        raise AgentUpstreamError("local virus profile unavailable: %s" % _safe_error(exc), 503)
    if not bundle:
        return {
            "available": False,
            "species": species,
            "reason": "no 2026-12 profile bundle for this name",
            "links": {"page": "/viruspage/?name=" + quote(species, safe="")},
        }
    return {
        "available": True,
        "species": species,
        "matched_name": profile.get("matched_name") or bundle.get("name"),
        "taxonomy": profile.get("taxonomy") or {},
        "hosts": (profile.get("hosts") or [])[:10],
        "vectors": (profile.get("vectors") or [])[:10],
        "bundle": bundle,
        "links": {
            "page": bundle.get("page") or ("/viruspage/?name=" + quote(species, safe="")),
            "static_page": bundle.get("static_page") or "",
            "diseases": "/diseases/?virus=" + quote(bundle.get("name") or species, safe=""),
            "regulatory": "/regulatory/?virus=" + quote(bundle.get("name") or species, safe=""),
            "alerts": "/alerts/?virus=" + quote(bundle.get("name") or species, safe=""),
            "explore": "/explore/",
        },
    }


def _surveillance_needles(species: str) -> List[str]:
    needles = []
    sp = (species or "").strip().lower()
    if sp:
        needles.append(sp)
    try:
        import species_profile
        bundle = species_profile.virus_bundle(species) if species else {}
        for key in ("name", "ictv"):
            val = (bundle.get(key) or "").strip().lower()
            if val and val not in needles:
                needles.append(val)
    except Exception:
        pass
    return needles


def _run_surveillance_query(cfg: Dict[str, Any], params: Dict[str, Any]) -> Dict[str, Any]:
    query = str(params.get("query") or "").strip()
    species = _clean_species(str(params.get("species") or "")) or _resolve_species_name(query)
    country = str(params.get("country") or "").strip().lower()
    try:
        limit = int(params.get("limit") or 10)
    except (TypeError, ValueError):
        limit = 10
    limit = max(1, min(50, limit))
    needles = _surveillance_needles(species)
    tokens = [t.lower() for t in re.findall(r"[A-Za-z\u4e00-\u9fff]{3,}", query)][:12]
    stop = {"the", "and", "for", "with", "from", "which", "what", "latest", "show",
            "list", "outbreak", "outbreaks", "quarantine", "status", "virus", "viruses",
            "record", "records", "country", "countries", "plant", "please", "about"}
    tokens = [t for t in tokens if t not in stop and t not in needles]

    def match_text(hay: str) -> bool:
        low = (hay or "").lower()
        if needles and any(n in low for n in needles):
            return True
        if not needles and tokens and any(t in low for t in tokens):
            return True
        return False

    outbreaks = []
    try:
        rows = _load_local_json("data/site/outbreak_context.json")
        for e in rows if isinstance(rows, list) else []:
            if e.get("tier") not in ("official_alert", "official_report"):
                continue
            hay = " ".join(str(e.get(k) or "") for k in
                           ("title", "pest_name_raw", "virus_ictv_name", "country_raw",
                            "country_iso3", "summary"))
            if country and country not in hay.lower():
                continue
            if needles or tokens:
                if not match_text(hay):
                    continue
            elif country:
                pass
            else:
                continue
            outbreaks.append({
                "date": e.get("date") or e.get("date_published") or "",
                "country": e.get("country_raw") or e.get("country_iso3") or "",
                "tier": e.get("tier"),
                "source": e.get("source_name") or e.get("source_id") or "",
                "virus": e.get("virus_ictv_name") or "",
                "title": (e.get("title") or "")[:200],
                "url": e.get("source_url") or "",
            })
    except AgentUpstreamError:
        rows = []
    outbreaks.sort(key=lambda r: r.get("date") or "", reverse=True)

    regulations = []
    try:
        rows = _load_local_json("data/site/virus_regulatory_status.json")
        for r in rows if isinstance(rows, list) else []:
            hay = " ".join(str(r.get(k) or "") for k in
                           ("virus_ictv_name", "virus_name_raw", "jurisdiction_name",
                            "status_raw", "status_group", "authority"))
            if country and country not in hay.lower():
                continue
            if needles and not any(n in hay.lower() for n in needles):
                continue
            if not needles and tokens and not any(t in hay.lower() for t in tokens):
                continue
            if not needles and not tokens and not country:
                continue
            regulations.append({
                "virus": r.get("virus_ictv_name") or r.get("virus_name_raw") or "",
                "jurisdiction": r.get("jurisdiction_name") or r.get("iso3") or "",
                "status": r.get("status_raw") or r.get("status_group") or "",
                "authority": r.get("authority") or "",
                "year": r.get("year") or str(r.get("effective_date") or "")[:4],
                "source_url": r.get("source_url") or "",
            })
    except AgentUpstreamError:
        rows = []

    return {
        "species": species,
        "country": country,
        "outbreak_total": len(outbreaks),
        "regulation_total": len(regulations),
        "outbreaks": outbreaks[:limit],
        "regulations": regulations[:limit],
        "links": {
            "alerts": "/alerts/?q=" + quote(species or query[:80], safe=""),
            "regulatory": "/regulatory/?q=" + quote(species or country or query[:80], safe=""),
            "explore_control": "/explore/control/",
            "explore_quarantine": "/explore/quarantine/",
        },
    }


def _run_explore_query(cfg: Dict[str, Any], params: Dict[str, Any]) -> Dict[str, Any]:
    dimension = str(params.get("dimension") or "").strip()
    if dimension not in _EXPLORE_DIMENSIONS:
        dimension = detect_explore_dimension(str(params.get("query") or ""))
    try:
        limit = int(params.get("limit") or 10)
    except (TypeError, ValueError):
        limit = 10
    limit = max(1, min(50, limit))
    data = _load_local_json("data/site/explore/explore_index.json")
    dims = (data or {}).get("dimensions") or {}
    if not dimension or dimension not in dims:
        return {
            "dimension": "",
            "totals": (data or {}).get("totals") or {},
            "dimensions": [{
                "key": k,
                "title": v.get("title_en") or k,
                "title_zh": v.get("title_zh") or k,
                "desc": v.get("desc_en") or "",
                "rows": len(v.get("rows") or []),
            } for k, v in dims.items()],
            "links": {"page": "/explore/"},
        }
    d = dims[dimension]
    rows = []
    for r in (d.get("rows") or [])[:limit]:
        rows.append({
            "label": r.get("label") or "",
            "iso3": r.get("iso3") or "",
            "value": r.get("value"),
            "value2": r.get("value2"),
            "value3": r.get("value3"),
            "tags": (r.get("tags") or [])[:5],
            "examples": (r.get("examples") or [])[:5],
        })
    slug = _EXPLORE_DIMENSIONS[dimension][0]
    return {
        "dimension": dimension,
        "title": d.get("title_en") or dimension,
        "title_zh": d.get("title_zh") or dimension,
        "description": d.get("desc_en") or "",
        "totals": (data or {}).get("totals") or {},
        "rows": rows,
        "links": {"page": "/explore/" + slug + "/"},
    }


def _run_job_status(cfg: Dict[str, Any], params: Dict[str, Any]) -> Dict[str, Any]:
    job_id = str(params.get("job_id") or "").strip()
    if not job_id:
        raise AgentInputError("A job id is required.")
    service = str(params.get("service") or "").strip().lower()
    services = [service] if service in ("taxablast", "evolution", "docking") else \
        ["taxablast", "evolution", "docking"]
    last_error = ""
    for svc in services:
        try:
            if svc == "taxablast":
                data = _http_json("GET", TAXABLAST_STATUS_URL + quote(job_id, safe=""))
                job = (data or {}).get("job") or {}
                return {
                    "service": svc, "job_id": job_id,
                    "status": job.get("status") or "",
                    "title": job.get("name") or "",
                    "message": job.get("message") or "",
                    "created": job.get("created"), "updated": job.get("updated"),
                    "links": {
                        "page": "/taxablast/?job=" + quote(job_id, safe=""),
                        "status": "/taxablast/api/jobs/" + quote(job_id, safe=""),
                        "download": "/taxablast/api/jobs/" + quote(job_id, safe="") + "/download.zip",
                    },
                }
            if svc == "evolution":
                data = _http_json("GET", EVOLUTION_STATUS_URL + quote(job_id, safe=""))
                return {
                    "service": svc, "job_id": job_id,
                    "status": (data or {}).get("state") or (data or {}).get("status") or "",
                    "title": (data or {}).get("title") or "",
                    "message": (data or {}).get("message") or "",
                    "stage": (data or {}).get("stage") or "",
                    "links": {
                        "page": "/tools/evolution/?jobID=" + quote(job_id, safe=""),
                        "status": "/tools/evolution/api/jobs/" + quote(job_id, safe=""),
                    },
                }
            data = _http_json("GET", DOCKING_STATUS_URL + quote(job_id, safe=""))
            return {
                "service": svc, "job_id": job_id,
                "status": (data or {}).get("status") or "",
                "kind": (data or {}).get("kind") or "",
                "scores": ((data or {}).get("scores") or [])[:5],
                "links": {"page": "/docking/", "status": "/docking-api/api/job/" + quote(job_id, safe="")},
            }
        except AgentUpstreamError as exc:
            last_error = str(exc)
            continue
    raise AgentUpstreamError("job not found or service unavailable: %s" % _safe_error(last_error, 200))


def _run_sra_query(cfg: Dict[str, Any], params: Dict[str, Any]) -> Dict[str, Any]:
    species = _clean_species(str(params.get("species") or "")) or \
        _resolve_species_name(str(params.get("query") or ""))
    rank = str(params.get("rank") or "species").lower()
    if rank not in ("species", "genus", "family"):
        rank = "species"
    side = str(params.get("side") or "").lower()
    if side not in ("plant", "insect"):
        side = ""
    try:
        limit = int(params.get("limit") or 10)
    except (TypeError, ValueError):
        limit = 10
    limit = max(1, min(50, limit))
    if side:
        data = _http_json("GET", SRA_API_URL + side,
                          params={"level": rank, "q": species, "limit": limit},
                          timeout=15)
    else:
        data = _http_json("GET", SRA_API_URL + "virus",
                          params={"rank": rank, "q": species, "limit": limit},
                          timeout=15)
    rows = (data or {}).get("rows") or []
    return {
        "species": species,
        "rank": rank,
        "side": side or "virus",
        "total": (data or {}).get("total", len(rows)),
        "rows": rows[:limit],
        "links": {
            "page": "/sra/virus" if not side else "/sra/",
            "overview": "/sra/",
        },
    }


def _run_docking_catalog(cfg: Dict[str, Any], params: Dict[str, Any]) -> Dict[str, Any]:
    kind = str(params.get("kind") or "receptors").strip().lower()
    if kind not in ("receptors", "ligands"):
        kind = "receptors"
    q = str(params.get("query") or "").strip()
    if len(q) > 60:
        q = extract_species(q) or q[:60]
    try:
        limit = int(params.get("limit") or 10)
    except (TypeError, ValueError):
        limit = 10
    limit = max(1, min(50, limit))
    data = _http_json("GET", DOCKING_CATALOG_URL + kind,
                      params={"q": q, "limit": limit}, timeout=10)
    items = (data or {}).get("items") or []
    return {
        "kind": kind,
        "query": q,
        "total": (data or {}).get("total", len(items)),
        "items": items[:limit],
        "links": {"page": "/docking/"},
    }


def _run_knowledge_query(cfg: Dict[str, Any], params: Dict[str, Any]) -> Dict[str, Any]:
    if requests is None:
        raise AgentUpstreamError("python-requests is not installed on the server.")
    query = str(params.get("query") or "").strip()
    if not query:
        raise AgentInputError("A non-empty query is required.")
    query, _ = _truncate_query(query)
    payload = {"query": query, "top_k": 5}
    last_error = "knowledge service unreachable"
    data: Dict[str, Any] = {}
    for idx, url in enumerate(KNOWLEDGE_URLS):
        try:
            resp = requests.post(url, json=payload, timeout=KNOWLEDGE_TIMEOUT)
        except Exception as exc:
            last_error = "knowledge service unreachable: %s" % _safe_error(exc)
            if idx < len(KNOWLEDGE_URLS) - 1:
                continue
            raise AgentUpstreamError(last_error)
        if resp.status_code in (404, 405) and idx < len(KNOWLEDGE_URLS) - 1:
            last_error = "knowledge route HTTP %s at %s" % (resp.status_code, url)
            continue
        if resp.status_code != 200:
            detail = _safe_error(resp.text, 200)
            raise AgentUpstreamError(
                "knowledge service returned HTTP %s: %s" % (resp.status_code, detail)
            )
        data = _upstream_json(resp)
        break
    answer = str(data.get("answer") or "").strip()
    if not answer:
        if data.get("error"):
            raise AgentUpstreamError(
                "knowledge service error: %s" % _safe_error(data.get("error"))
            )
        raise AgentUpstreamError("knowledge service returned no answer")
    citations = data.get("sources")
    if not isinstance(citations, list):
        citations = data.get("citations") if isinstance(data.get("citations"), list) else []
    excerpt = answer[:600] + ("…" if len(answer) > 600 else "")
    return {
        "answer_excerpt": excerpt,
        "answer_chars": len(answer),
        "citation_count": len(citations),
        "citation_valid": data.get("citation_valid"),
        "route": data.get("route"),
        "link": "/knowledge/?aq=" + quote(query, safe=""),
    }


# ── Reference dataset export + Explorer summary (read-only) ──
# 参考集：data/site/Plant_Virus_Ref.Info.tsv + Plant_Virus_Ref.fasta（9,183 条）。
# 只做本地文件筛选与下载，不接受 URL / SQL / 路径参数。
_REF_CACHE = {"mtime": None, "header": [], "rows": []}
_EXPORT_MAX_ROWS = 5000
IDENTIFY_BASE = "http://127.0.0.1:5004"

_RE_DATASET = re.compile(
    r"(?:导出|下载|export|download)[^。！？\n]{0,48}"
    r"(?:序列|fasta|metadata|表格|table|宿主|host|记录|records)"
    r"|(?:宿主表|时空|时间分布|空间分布|按年份|按国家|"
    r"host\s+table|temporal|spatial|by\s+year|by\s+country)"
    r"|(?:explorer)[^。！？\n]{0,16}(?:导出|汇总|统计|export|summary)",
    re.IGNORECASE,
)


def _pipeline_data_path(rel: str):
    for base in (Path("/opt/plant_virus_db/plant_virus_db_pipeline"), MODULE_DIR.parent.parent.parent):
        p = base / rel
        if p.exists():
            return p
    return None


def _ref_info_path():
    return _pipeline_data_path("data/site/Plant_Virus_Ref.Info.tsv")


def _ref_fasta_path():
    return _pipeline_data_path("data/site/Plant_Virus_Ref.fasta")


def _load_ref_info():
    p = _ref_info_path()
    if p is None:
        return None, []
    try:
        mtime = p.stat().st_mtime
    except OSError:
        return None, []
    if _REF_CACHE["mtime"] == mtime:
        return _REF_CACHE["header"], _REF_CACHE["rows"]
    import csv
    with open(p, encoding="utf-8", errors="ignore") as f:
        reader = csv.DictReader(f, delimiter="\t")
        header = list(reader.fieldnames or [])
        rows = [dict(r) for r in reader]
    _REF_CACHE.update({"mtime": mtime, "header": header, "rows": rows})
    return header, rows


def _clean_filter(value) -> str:
    return str(value or "").strip()[:120]


def _ref_matches(row, species, host, country, year) -> bool:
    if species:
        hay = " ".join(str(row.get(k) or "") for k in (
            "Species_ICTV", "Species_NCBI", "Species_Canonical",
            "Virus name(s)", "VMR_Species",
        )).lower()
        if species.lower() not in hay:
            return False
    if host and host.lower() not in str(row.get("Host") or "").lower():
        return False
    if country and country.lower() not in str(row.get("Geo_Location") or "").lower():
        return False
    if year and not str(row.get("Collection_Date") or "").startswith(str(year)):
        return False
    return True


def _filter_ref_rows(species="", host="", country="", year=""):
    _, rows = _load_ref_info()
    return [r for r in rows if _ref_matches(r, species, host, country, year)]


def _count_pairs(rows, key, limit=8):
    counts = {}
    for r in rows:
        v = str(r.get(key) or "").strip()
        if not v:
            continue
        if key == "Geo_Location":
            v = v.split(":")[0].split(";")[0].strip()
        counts[v] = counts.get(v, 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]


def _year_counts(rows, limit=10):
    counts = {}
    for r in rows:
        v = str(r.get("Collection_Date") or "").strip()[:4]
        if v.isdigit():
            counts[v] = counts.get(v, 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]


def _export_query(kind: str, species="", host="", country="", year="") -> str:
    from urllib.parse import urlencode
    return "/api/agent/export?" + urlencode({
        "kind": kind, "species": species, "host": host,
        "country": country, "year": year,
    })


def _run_dataset_export(cfg: Dict[str, Any], params: Dict[str, Any]) -> Dict[str, Any]:
    species = _clean_filter(params.get("species"))
    host = _clean_filter(params.get("host"))
    country = _clean_filter(params.get("country"))
    year = _clean_filter(params.get("year"))
    _, rows = _load_ref_info()
    if not rows:
        return {"available": False, "reason": "reference dataset unavailable", "blocks": []}
    matched = _filter_ref_rows(species, host, country, year)
    hosts = _count_pairs(matched, "Host")
    countries = _count_pairs(matched, "Geo_Location")
    years = _year_counts(matched)
    total = len(matched)
    capped = total > _EXPORT_MAX_ROWS
    fasta_url = _export_query("fasta", species, host, country, year)
    meta_url = _export_query("meta", species, host, country, year)
    explorer = "/explorer/"
    if species:
        explorer += "?profile=" + quote(species, safe="")
    fields = [
        {"label": "匹配记录", "value": f"{total:,}"},
        {"label": "宿主种类", "value": f"{len(hosts)}"},
        {"label": "国家/地区", "value": f"{len(countries)}"},
        {"label": "年份跨度", "value": (f"{years[-1][0]}–{years[0][0]}" if years else "n/a")},
    ]
    blocks = [
        {"type": "fields", "title": "参考集筛选结果",
         "subtitle": species or host or "全部记录", "fields": fields},
        {"type": "bars", "title": "按年份的记录数",
         "items": [{"label": y, "value": n} for y, n in years]},
        {"type": "bars", "title": "记录最多的国家/地区",
         "items": [{"label": c, "value": n} for c, n in countries]},
        {"type": "table", "title": "宿主表（Top）",
         "columns": ["Host", "Records"],
         "rows": [[h, str(n)] for h, n in hosts]},
        {"type": "links", "title": "下载与联动", "items": [
            {"label": "下载 FASTA", "href": fasta_url},
            {"label": "下载元数据 TSV", "href": meta_url},
            {"label": "在 Explorer 打开", "href": explorer},
        ]},
    ]
    text = f"Matched {total:,} reference records"
    if species:
        text += f" for {species}"
    if host:
        text += f" (host contains {host})"
    if year:
        text += f" (year {year})"
    text += "."
    if capped:
        text += f" FASTA export is capped at {_EXPORT_MAX_ROWS:,} records."
    return {
        "available": True,
        "species": species, "host": host, "country": country, "year": year,
        "total": total, "capped": capped,
        "links": {"fasta": fasta_url, "meta": meta_url, "explorer": explorer},
        "blocks": blocks,
        "answer": text,
    }


def _export_endpoint():
    kind = (request.args.get("kind") or "fasta").lower()
    if kind not in ("fasta", "meta"):
        return _error_response("invalid_kind", "kind must be fasta or meta.", 400)
    species = _clean_filter(request.args.get("species"))
    host = _clean_filter(request.args.get("host"))
    country = _clean_filter(request.args.get("country"))
    year = _clean_filter(request.args.get("year"))
    rows = _filter_ref_rows(species, host, country, year)
    if not rows:
        return _error_response("no_rows", "No reference records match these filters.", 404)
    safe = "".join(ch if (ch.isalnum() or ch in "-_.") else "_" for ch in (species or "reference"))[:60]
    if kind == "meta":
        header, _ = _load_ref_info()
        import csv
        import io
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=header, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        for r in rows[:10000]:
            w.writerow(r)
        return Response(
            buf.getvalue(), mimetype="text/tab-separated-values",
            headers={"Content-Disposition": f'attachment; filename="pvdb_{safe}.tsv"'},
        )
    accessions = set()
    for r in rows[:_EXPORT_MAX_ROWS]:
        acc = str(r.get("Accession") or "").strip()
        if acc:
            accessions.add(acc)
            accessions.add(acc.split(".")[0])
    path = _ref_fasta_path()
    if path is None:
        return _error_response("dataset_unavailable", "Reference FASTA is not available.", 503)

    def gen():
        keep = False
        with open(path, encoding="utf-8", errors="ignore") as f:
            for line in f:
                if line.startswith(">"):
                    acc = line[1:].split()[0]
                    keep = acc in accessions or acc.split(".")[0] in accessions
                    if keep:
                        yield line
                elif keep:
                    yield line

    return Response(
        gen(), mimetype="text/x-fasta",
        headers={"Content-Disposition": f'attachment; filename="pvdb_{safe}.fasta"'},
    )


def _identify_get(path: str):
    if requests is None:
        return None
    try:
        r = requests.get(IDENTIFY_BASE + path, timeout=HTTP_TIMEOUT)
        if r.status_code == 200:
            return r.json()
    except Exception:
        return None
    return None


def _classify_result_endpoint(job_id):
    if not re.match(r"^[A-Za-z0-9_-]{1,64}$", str(job_id or "")):
        return _error_response("invalid_job_id", "Invalid job id.", 400)
    status = _identify_get("/identify/status/" + quote(job_id, safe=""))
    if not status:
        return _error_response("not_found", "Classification job not found.", 404)
    st = str(status.get("status") or "")
    if st not in ("done", "no_result", "failed", "timeout"):
        return _json_response({"status": st, "done": False,
                               "message": "Job is still running."})
    report = _identify_get("/identify/report/" + quote(job_id, safe="")) or []
    classes = _identify_get("/identify/classifications/" + quote(job_id, safe="")) or []
    items = []
    for r in report[:12]:
        try:
            n = int(float(r.get("count") or 0))
        except (TypeError, ValueError):
            continue
        name = str(r.get("name") or "").strip()
        if name:
            items.append({"label": name, "value": n})
    rows = []
    for c in classes[:10]:
        rows.append([
            str(c.get("classified") or ""),
            str(c.get("name") or ""),
            str(c.get("rank") or ""),
            str(c.get("score") or ""),
        ])
    total = sum(i["value"] for i in items) if items else 0
    top = items[0]["label"] if items else "n/a"
    fields = [
        {"label": "状态", "value": st},
        {"label": "报告条目", "value": f"{len(report)}"},
        {"label": "Top taxon", "value": top},
    ]
    blocks = [{"type": "fields", "title": "鉴定结果", "fields": fields}]
    if items:
        blocks.append({"type": "bars", "title": "分类报告（Top）", "items": items})
    if rows:
        blocks.append({"type": "table", "title": "Contig 命中（Top）",
                       "columns": ["Contig", "Taxon", "Rank", "Score"], "rows": rows})
    summary = (f"Identify job {job_id}: status={st}; top taxon {top}; "
               f"{total} reads/contigs in the top report rows.")
    return _json_response({"status": st, "done": True, "summary": summary, "blocks": blocks})


def _run_phylo_temporal(params: Dict[str, Any], mode: str) -> Dict[str, Any]:
    job_id = str(params.get("job_id") or "").strip()
    if not re.fullmatch(r"vgv_[0-9]{8}_[0-9]{6}_(?:[0-9a-f]{32}|[0-9a-f]{8})", job_id):
        raise AgentInputError("A valid vgv_ job id is required.")
    base = EVOLUTION_TEMPORAL_URL + quote(job_id, safe="")
    doc = _http_json("GET", base + "/temporal", timeout=20)
    if not (isinstance(doc, dict) and doc.get("ok")):
        status = str((doc or {}).get("status") or "")
        if status != "running":
            _http_json("POST", base + "/temporal", json={}, timeout=20)
        deadline = time.time() + 90
        doc = None
        while time.time() < deadline:
            time.sleep(2)
            st = _http_json("GET", base, timeout=15)
            ts = ((st or {}).get("stages") or {}).get("temporal")
            if ts == "done":
                doc = _http_json("GET", base + "/temporal", timeout=20)
                break
            if ts == "error":
                raise AgentUpstreamError(
                    "temporal analysis failed: %s"
                    % _safe_error((st or {}).get("message") or "unknown error", 200))
        if not (isinstance(doc, dict) and doc.get("ok")):
            raise AgentUpstreamError(
                "temporal analysis is still running; query job status later via job_status.")
    links = {
        "page": "/tools/evolution/?jobID=" + quote(job_id, safe="") + "&step=tree",
        "temporal_api": "/tools/evolution/api/jobs/" + quote(job_id, safe="") + "/temporal",
        "csv": "/tools/evolution/api/jobs/" + quote(job_id, safe="") + "/temporal?format=csv",
        "pdf": "/tools/evolution/api/jobs/" + quote(job_id, safe="") + "/temporal?format=pdf",
    }
    out: Dict[str, Any] = {"job_id": job_id, "generated": doc.get("generated"),
                           "n_tips": doc.get("n_tips"), "links": links}
    if mode == "tdrp":
        out["deeppow"] = {k: v for k, v in (doc.get("deeppow") or {}).items()
                          if k not in ("points", "curve")}
        out["caveat"] = ("Mode A rates on a TreeTime job are derived from TreeTime "
                         "branch lengths; BEAST relaxed-clock rates are preferred "
                         "for definitive TDRP inference.")
    else:
        out["mantel"] = {k: v for k, v in (doc.get("mantel") or {}).items()
                         if k != "points"}
        out["rtt"] = {k: v for k, v in (doc.get("rtt") or {}).items()
                      if k != "points"}
        out["notes"] = doc.get("notes")
    return out


def _run_temporal_signal(cfg: Dict[str, Any], params: Dict[str, Any]) -> Dict[str, Any]:
    return _run_phylo_temporal(params, "temporal")


def _run_tdrp_analysis(cfg: Dict[str, Any], params: Dict[str, Any]) -> Dict[str, Any]:
    return _run_phylo_temporal(params, "tdrp")


_EXECUTORS = {
    "species_lookup": _run_species_lookup,
    "find_virus": _run_find_virus,
    "dataset_export": _run_dataset_export,
    "primer_design": _run_primer_design,
    "classify_contigs": _run_classify_contigs,
    "knowledge_query": _run_knowledge_query,
    "taxablast": _run_taxablast,
    "evolution": _run_evolution,
    "virus_profile": _run_virus_profile,
    "surveillance_query": _run_surveillance_query,
    "explore_query": _run_explore_query,
    "job_status": _run_job_status,
    "docking_catalog": _run_docking_catalog,
    "sra_query": _run_sra_query,
    "temporal_signal": _run_temporal_signal,
    "tdrp_analysis": _run_tdrp_analysis,
}


def _summarize_result(task_type: str, result: Dict[str, Any]) -> str:
    if task_type == "species_lookup":
        if not result.get("available"):
            return "available=false; pointer=%s" % result.get("pointer")
        if "matches" in result:
            return "available=true; matches=%d" % len(result.get("matches") or [])
        return "available=true; overview_stats=true"
    if task_type == "find_virus":
        return "candidates=%d; family=%s; vector=%s" % (
            len(result.get("candidates") or []),
            result.get("family"),
            result.get("vector"),
        )
    if task_type == "dataset_export":
        return "matched=%s; species=%s; host=%s; year=%s" % (
            result.get("total"), result.get("species"),
            result.get("host"), result.get("year"))
    if task_type in ("primer_design", "classify_contigs"):
        return "job_id=%s; status=%s" % (result.get("job_id"), result.get("status"))
    if task_type == "knowledge_query":
        return "answer_chars=%s; citations=%s" % (
            result.get("answer_chars"),
            result.get("citation_count"),
        )
    if task_type in ("taxablast", "evolution"):
        return "job_id=%s; status=%s; accessions=%s" % (
            result.get("job_id"), result.get("status"), result.get("accessions_count"))
    if task_type == "virus_profile":
        b = result.get("bundle") or {}
        return "available=%s; diseases=%d; quarantine=%d; outbreaks=%d; ai_summary=%s" % (
            result.get("available"), len(b.get("diseases") or []),
            len(b.get("regulations") or []), len(b.get("outbreaks") or []),
            bool((b.get("ai_summary") or {}).get("en") or (b.get("ai_summary") or {}).get("zh")))
    if task_type == "surveillance_query":
        return "outbreaks=%s; regulations=%s; species=%s; country=%s" % (
            result.get("outbreak_total"), result.get("regulation_total"),
            result.get("species"), result.get("country"))
    if task_type == "explore_query":
        return "dimension=%s; rows=%s" % (
            result.get("dimension"), len(result.get("rows") or []))
    if task_type == "job_status":
        return "service=%s; job_id=%s; status=%s" % (
            result.get("service"), result.get("job_id"), result.get("status"))
    if task_type == "docking_catalog":
        return "kind=%s; total=%s; returned=%s" % (
            result.get("kind"), result.get("total"), len(result.get("items") or []))
    if task_type == "sra_query":
        return "side=%s; rank=%s; total=%s; species=%s" % (
            result.get("side"), result.get("rank"), result.get("total"),
            result.get("species"))
    if task_type == "temporal_signal":
        m = result.get("mantel") or {}
        r = result.get("rtt") or {}
        return "job_id=%s; mantel_r=%s; mantel_p=%s; rtt_r2=%s" % (
            result.get("job_id"), m.get("r"), m.get("p"), r.get("r_squared"))
    if task_type == "tdrp_analysis":
        p = result.get("deeppow") or {}
        return "job_id=%s; k=%s; delta_bic=%s; status=%s" % (
            result.get("job_id"), p.get("k"), p.get("delta_bic"), p.get("status"))
    if task_type == "research":
        state = result.get("state") if isinstance(result.get("state"), dict) else {}
        sources = state.get("sources") if isinstance(state.get("sources"), dict) else {}
        return "termination=%s; %s" % (
            result.get("termination"),
            state.get("evidence_digest")
            or "facts=%d; kb=%s; db=%s; web=%s"
            % (
                len(result.get("evidence_ledger") or []),
                (sources.get("kb") or {}).get("facts", 0),
                (sources.get("db") or {}).get("facts", 0),
                (sources.get("web") or {}).get("facts", 0),
            ),
        )
    return "ok"


# ---------------------------------------------------------------------------
# Research runtime loading (lazy, same directory as this module)
# ---------------------------------------------------------------------------

def _load_research_runtime():
    """Import ``agent_research`` (same directory) on first use.

    Kept lazy so ``agent_api`` stays importable on its own (the module is
    copied next to the production entrypoint) and so a missing research
    runtime degrades to a normal run error instead of an import failure.
    """
    try:
        import agent_research  # type: ignore

        return agent_research
    except Exception:
        pass
    import importlib.util
    import sys as _sys

    path = MODULE_DIR / "agent_research.py"
    if not path.is_file():
        raise AgentUpstreamError("research runtime (agent_research.py) is not installed")
    name = "pvdb_agent_research"
    module = _sys.modules.get(name)
    if module is None:
        spec = importlib.util.spec_from_file_location(name, str(path))
        if spec is None or spec.loader is None:  # pragma: no cover - defensive
            raise AgentUpstreamError("research runtime cannot be loaded")
        module = importlib.util.module_from_spec(spec)
        _sys.modules[name] = module
        try:
            spec.loader.exec_module(module)  # type: ignore[union-attr]
        except Exception as exc:  # pragma: no cover - broken install
            _sys.modules.pop(name, None)
            raise AgentUpstreamError("research runtime failed to load: %s" % _safe_error(exc))
    return module


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def _env_int(name: str, default: int, low: int, high: int) -> int:
    raw = os.environ.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return default
    return max(low, min(value, high))


def load_config(
    app=None, overrides: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """Resolve runtime config from env, app config, then explicit overrides."""
    cfg: Dict[str, Any] = {
        "log_path": Path(
            os.environ.get("PVDB_AI_LOG") or str(DEFAULT_LOG_PATH)
        ).expanduser(),
        "plan_ttl": _env_int("PVDB_AGENT_PLAN_TTL", DEFAULT_PLAN_TTL, 1, 86400),
        "max_fasta": _env_int(
            "PVDB_AGENT_MAX_FASTA", DEFAULT_MAX_FASTA, 1024, 50 * 1024 * 1024
        ),
        "primer_db": Path(
            os.environ.get("PVDB_PRIMER_DB") or str(DEFAULT_PRIMER_DB)
        ).expanduser(),
    }

    if app is not None:
        # Optional app hooks: app.config["PRIMER_DB_PATH"] or app.config["PVDB_AGENT"].
        if app.config.get("PRIMER_DB_PATH"):
            cfg["primer_db"] = Path(str(app.config["PRIMER_DB_PATH"])).expanduser()
        agent_cfg = app.config.get("PVDB_AGENT")
        if isinstance(agent_cfg, dict):
            cfg.update(agent_cfg)

    if overrides:
        cfg.update(overrides)

    cfg["log_path"] = Path(str(cfg["log_path"])).expanduser()
    cfg["primer_db"] = Path(str(cfg["primer_db"])).expanduser()
    try:
        cfg["plan_ttl"] = float(cfg["plan_ttl"])
    except (TypeError, ValueError):
        cfg["plan_ttl"] = float(DEFAULT_PLAN_TTL)
    try:
        cfg["max_fasta"] = int(cfg["max_fasta"])
    except (TypeError, ValueError):
        cfg["max_fasta"] = DEFAULT_MAX_FASTA
    return cfg


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------

def _json_response(payload: Dict[str, Any], status: int = 200) -> Response:
    return Response(
        json.dumps(payload, ensure_ascii=False),
        status=status,
        content_type="application/json; charset=utf-8",
    )


def _error_response(code: str, message: str, status: int) -> Response:
    return _json_response({"ok": False, "code": code, "error": message}, status=status)


def _tail_jsonl(path: Path, limit: int) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    read_bytes = 512 * 1024
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - read_bytes))
            raw = fh.read()
    except OSError:
        return []
    text = raw.decode("utf-8", errors="replace")
    lines = [line for line in text.splitlines() if line.strip()]
    if size > len(raw):
        lines = lines[1:]  # drop the partial first line of the tail window
    entries: List[Dict[str, Any]] = []
    for line in lines[-limit:]:
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            entries.append(obj)
    return entries


# ---------------------------------------------------------------------------
# Route registration
# ---------------------------------------------------------------------------

def register_agent_routes(app, config: Optional[Dict[str, Any]] = None) -> None:
    """Register /api/agent/{plan,run,log,trace/<plan_id>,health} on a Flask app.

    ``config`` may override ``log_path``, ``plan_ttl``, ``max_fasta`` and
    ``primer_db`` (mainly for tests).  No authentication is added here; the
    reverse proxy is expected to rate-limit these endpoints.
    """
    cfg = load_config(app, config)
    app.extensions["pvdb_agent"] = cfg

    def _plan_endpoint():
        started = time.perf_counter()
        request_id = _now_request_id()
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return _error_response(
                "invalid_json", "JSON body with a 'message' field is required.", 400
            )
        message = data.get("message")
        if not isinstance(message, str) or not message.strip():
            return _error_response("missing_message", "'message' must be a non-empty string.", 400)
        message = message.strip()
        if len(message.encode("utf-8", errors="ignore")) > cfg["max_fasta"] + 64 * 1024:
            _append_log(
                cfg,
                {
                    "request_id": request_id,
                    "event": "plan",
                    "task_type": None,
                    "params_keys": [],
                    "tool": None,
                    "status": "rejected",
                    "error": "message too large",
                    "duration_ms": (time.perf_counter() - started) * 1000,
                    "output_summary": "rejected before planning",
                },
                app,
            )
            return _error_response(
                "message_too_large",
                "Message exceeds %d bytes." % (cfg["max_fasta"] + 64 * 1024),
                413,
            )

        context = data.get("context")
        context = context.strip()[:64] if isinstance(context, str) else ""
        page_url = data.get("page_url")
        page_url = page_url.strip()[:2048] if isinstance(page_url, str) else ""
        # conversation is accepted for API symmetry but intentionally unused:
        # this planner is deterministic and does not call an LLM.
        _cleanup_plans(cfg)

        try:
            internal = _build_plan(message, context, cfg, page_url)
        except AgentInputError as exc:
            _append_log(
                cfg,
                {
                    "request_id": request_id,
                    "event": "plan",
                    "task_type": None,
                    "params_keys": [],
                    "tool": None,
                    "status": "rejected",
                    "error": str(exc),
                    "duration_ms": (time.perf_counter() - started) * 1000,
                    "output_summary": "rejected before planning",
                },
                app,
            )
            return _error_response("invalid_input", str(exc), 413)

        plan = internal["public"]
        task_type = plan["task_type"]
        internal["request_id"] = request_id
        if plan["requires_confirmation"]:
            with _PLANS_LOCK:
                _PLANS[plan["plan_id"]] = internal

        params_keys = sorted(internal["params"].keys())
        summary = "plan_id=%s; steps=%d; requires_confirmation=%s" % (
            plan["plan_id"],
            len(plan["steps"]),
            str(plan["requires_confirmation"]).lower(),
        )
        if plan.get("has_sequence"):
            summary += "; sequence_length=%d" % plan["sequence_length"]

        _append_log(
            cfg,
            {
                "request_id": request_id,
                "event": "plan",
                "task_type": task_type,
                "plan_id": plan["plan_id"],
                "params_keys": params_keys,
                "tool": TOOL_BY_TASK.get(task_type),
                "status": "planned" if plan["requires_confirmation"] else "unsupported",
                "error": None,
                "duration_ms": (time.perf_counter() - started) * 1000,
                "output_summary": summary,
            },
            app,
        )

        return _json_response(
            {
                "ok": True,
                "plan": plan,
                "prompt_sha256": PROMPT_SHA256,
                "planner_version": PLANNER_VERSION,
            }
        )

    def _run_endpoint():
        started = time.perf_counter()
        request_id = _now_request_id()
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return _error_response(
                "invalid_json", "JSON body with 'plan_id' and 'confirm' is required.", 400
            )
        plan_id = str(data.get("plan_id") or "").strip()
        if not plan_id:
            return _error_response("missing_plan_id", "'plan_id' is required.", 400)
        if data.get("confirm") is not True:
            _append_log(
                cfg,
                {
                    "request_id": request_id,
                    "event": "run",
                    "task_type": None,
                    "plan_id": plan_id,
                    "params_keys": [],
                    "tool": None,
                    "status": "rejected",
                    "error": "confirmation required",
                    "duration_ms": (time.perf_counter() - started) * 1000,
                    "output_summary": "run rejected: confirm != true",
                },
                app,
            )
            return _error_response(
                "confirmation_required",
                "Explicit confirmation is required: send {\"confirm\": true}.",
                400,
            )

        now = time.time()
        with _PLANS_LOCK:
            internal = _PLANS.get(plan_id)
            if internal is None:
                # Unknown, unsupported, consumed and already-cleaned, or expired
                # and cleaned: all indistinguishable client-side, so report 404.
                _append_log(
                    cfg,
                    {
                        "request_id": request_id,
                        "event": "run",
                        "task_type": None,
                        "plan_id": plan_id,
                        "params_keys": [],
                        "tool": None,
                        "status": "rejected",
                        "error": "plan not found",
                        "duration_ms": (time.perf_counter() - started) * 1000,
                        "output_summary": "run rejected: plan not found",
                    },
                    app,
                )
                return _error_response(
                    "plan_not_found", "Plan not found (it may have been consumed or expired).", 404
                )
            if internal["_expires_epoch"] <= now:
                _PLANS.pop(plan_id, None)
                _append_log(
                    cfg,
                    {
                        "request_id": request_id,
                        "event": "run",
                        "task_type": internal["public"]["task_type"],
                        "plan_id": plan_id,
                        "params_keys": sorted(internal["params"].keys()),
                        "tool": TOOL_BY_TASK.get(internal["public"]["task_type"]),
                        "status": "rejected",
                        "error": "plan expired",
                        "duration_ms": (time.perf_counter() - started) * 1000,
                        "output_summary": "run rejected: plan expired",
                    },
                    app,
                )
                return _error_response("plan_expired", "Plan expired; draft a new plan.", 410)
            plan = internal["public"]
            if not plan["requires_confirmation"]:
                return _error_response("plan_not_runnable", "This plan has no runnable tool.", 400)
            if internal["_consumed"]:
                return _error_response(
                    "plan_consumed", "Plan was already executed; draft a new plan.", 409
                )

        task_type = plan["task_type"]
        tool = TOOL_BY_TASK.get(task_type)

        # Merge request params over the plan's stored params (allow-listed keys only).
        raw_params = data.get("params")
        if raw_params is None:
            raw_params = {}
        if not isinstance(raw_params, dict):
            return _error_response("invalid_params", "'params' must be an object.", 400)
        if len(raw_params) > 20 or any(len(str(k)) > 64 for k in raw_params):
            return _error_response(
                "invalid_params", "Too many parameters or a parameter name is too long.", 400
            )
        allowed = ALLOWED_RUN_KEYS.get(task_type, set())
        unknown = sorted(set(raw_params.keys()) - allowed)
        if unknown:
            _append_log(
                cfg,
                {
                    "request_id": request_id,
                    "event": "run",
                    "task_type": task_type,
                    "plan_id": plan_id,
                    "params_keys": sorted(raw_params.keys()),
                    "tool": tool,
                    "status": "rejected",
                    "error": "unsupported params: " + ",".join(unknown),
                    "duration_ms": (time.perf_counter() - started) * 1000,
                    "output_summary": "run rejected: unsupported params",
                },
                app,
            )
            return _error_response(
                "unsupported_params",
                "Unsupported parameter key(s) for %s: %s"
                % (task_type, ", ".join(k[:64] for k in unknown[:10])),
                400,
            )

        effective = dict(internal["params"])
        # A run-supplied 'fasta' replaces a sequence stored with the plan;
        # if the caller sends both, 'sequence' wins deterministically.
        if raw_params.get("fasta") and not raw_params.get("sequence"):
            effective.pop("sequence", None)
        typed_keys = NON_STRING_RUN_KEYS.get(task_type, {})
        for key, value in raw_params.items():
            if key in typed_keys:
                # Bounded non-string parameters (research: include_web, max_steps).
                expected = typed_keys[key]
                if expected is bool:
                    if not isinstance(value, bool):
                        return _error_response(
                            "invalid_params", "Parameter '%s' must be a boolean." % key, 400
                        )
                elif expected is int:
                    if isinstance(value, bool) or not isinstance(value, int):
                        return _error_response(
                            "invalid_params", "Parameter '%s' must be an integer." % key, 400
                        )
                    lo, hi = INT_RUN_BOUNDS.get(
                        (task_type, key), (1, RESEARCH_MAX_STEPS_LIMIT))
                    value = max(lo, min(hi, value))
                effective[key] = value
                continue
            if not isinstance(value, str):
                return _error_response(
                    "invalid_params", "Parameter '%s' must be a string." % key, 400
                )
            if key in ("query", "species"):
                value = value.strip()[: max(MAX_QUERY_CHARS, MAX_SPECIES_CHARS)]
            elif key in ("fasta", "sequence"):
                if len(value.encode("utf-8", errors="ignore")) > cfg["max_fasta"]:
                    return _error_response(
                        "fasta_too_large",
                        "FASTA exceeds PVDB_AGENT_MAX_FASTA (%d bytes)." % cfg["max_fasta"],
                        413,
                    )
                value = value.strip()
            effective[key] = value
        if task_type in ("primer_design", "classify_contigs"):
            if effective.get("fasta") and effective.get("sequence"):
                effective.pop("fasta", None)  # 'sequence' wins; no ambiguity
            if not (effective.get("sequence") or effective.get("fasta")):
                return _error_response(
                    "missing_sequence",
                    "This task needs a FASTA or sequence in params.",
                    400,
                )
        if task_type in ("knowledge_query", "research") and not str(
            effective.get("query") or ""
        ).strip():
            return _error_response("missing_query", "This task needs a non-empty query.", 400)

        # Consume atomically right before execution (single-use plan).
        with _PLANS_LOCK:
            current = _PLANS.get(plan_id)
            if current is not internal or internal["_consumed"]:
                return _error_response(
                    "plan_consumed", "Plan was already executed; draft a new plan.", 409
                )
            internal["_consumed"] = True

        params_keys = sorted(k for k in effective.keys() if not str(k).startswith("_"))
        status = "ok"
        error_text = None
        http_status = 200
        result: Dict[str, Any] = {}
        consumed = True
        try:
            if task_type == "research":
                runtime = _load_research_runtime()
                run_params = dict(effective)
                run_params["_request_id"] = request_id
                run_params["_plan_id"] = plan_id
                result = runtime.run_research(
                    cfg,
                    run_params,
                    call_tool=_EXECUTORS,
                    logger=lambda entry: _append_log(cfg, entry, app),
                )
                if not isinstance(result, dict) or "answer" not in result:
                    raise AgentUpstreamError("research runtime returned no result")
            else:
                executor = _EXECUTORS[task_type]
                result = executor(cfg, effective)
        except AgentInputError as exc:
            status, error_text, http_status = "error", str(exc), 400
        except AgentUpstreamError as exc:
            status, error_text, http_status = "error", str(exc), exc.status
        except Exception as exc:  # defensive: never leak a traceback
            status, error_text, http_status = "error", "internal error: %s" % _safe_error(exc), 500
        finally:
            # Plans are single-use; release any in-memory FASTA right away.
            with _PLANS_LOCK:
                internal["params"].pop("sequence", None)
                internal["params"].pop("fasta", None)

        duration_ms = (time.perf_counter() - started) * 1000
        summary = (
            _summarize_result(task_type, result)
            if status == "ok"
            else "run failed"
        )
        _append_log(
            cfg,
            {
                "request_id": request_id,
                "event": "run",
                "task_type": task_type,
                "plan_id": plan_id,
                "params_keys": params_keys,
                "tool": tool,
                "status": status,
                "error": error_text,
                "duration_ms": duration_ms,
                "output_summary": summary,
                "termination": (
                    result.get("termination") if status == "ok" and task_type == "research" else None
                ),
            },
            app,
        )

        if status != "ok":
            return _json_response(
                {
                    "ok": False,
                    "code": "execution_failed",
                    "plan_id": plan_id,
                    "task_type": task_type,
                    "tool": tool,
                    "error": error_text,
                    "duration_ms": int(duration_ms),
                    "plan_consumed": consumed,
                },
                status=http_status,
            )

        return _json_response(
            {
                "ok": True,
                "plan_id": plan_id,
                "task_type": task_type,
                "tool": tool,
                "status": "ok",
                "result": result,
                "duration_ms": int(duration_ms),
                "prompt_sha256": PROMPT_SHA256,
            }
        )

    def _log_endpoint():
        raw_limit = request.args.get("limit", "50")
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError):
            limit = 50
        limit = max(1, min(limit, MAX_LOG_LIMIT))
        entries = _tail_jsonl(cfg["log_path"], limit)
        return _json_response(
            {
                "ok": True,
                "log_path": str(cfg["log_path"]),
                "count": len(entries),
                "entries": entries,
            }
        )

    def _trace_endpoint(plan_id: str):
        """Read-only trace for one plan: the matching JSONL entries.

        Used by the assistant's research trace viewer.  Filters by plan_id
        (plan/run/rejected/research_step rows all carry it), newest last, and
        caps the response at ``MAX_TRACE_ENTRIES``.
        """
        pid = str(plan_id or "").strip()
        if not pid or not re.fullmatch(r"[A-Za-z0-9_\-]{1,64}", pid):
            return _error_response("invalid_plan_id", "Invalid plan_id.", 400)
        matched = [
            entry
            for entry in _tail_jsonl(cfg["log_path"], MAX_TRACE_SCAN)
            if str(entry.get("plan_id") or "") == pid
        ]
        entries = matched[-MAX_TRACE_ENTRIES:]
        return _json_response(
            {
                "ok": True,
                "plan_id": pid,
                "count": len(entries),
                "entries": entries,
            }
        )

    def _health_endpoint():
        plans_in_memory = _cleanup_plans(cfg)
        return _json_response(
            {
                "status": "ok",
                "log_path": str(cfg["log_path"]),
                "plans_in_memory": plans_in_memory,
                "plan_ttl_seconds": cfg["plan_ttl"],
                "max_fasta_bytes": cfg["max_fasta"],
                "primer_db": str(cfg["primer_db"]),
                "prompt_sha256": PROMPT_SHA256,
                "planner_version": PLANNER_VERSION,
                "allowed_tools": sorted(v for v in TOOL_BY_TASK.values() if v),
            }
        )

    app.add_url_rule(
        "/api/agent/plan", "pvdb_agent_plan", _plan_endpoint, methods=["POST"]
    )
    app.add_url_rule(
        "/api/agent/run", "pvdb_agent_run", _run_endpoint, methods=["POST"]
    )
    app.add_url_rule(
        "/api/agent/log", "pvdb_agent_log", _log_endpoint, methods=["GET"]
    )
    app.add_url_rule(
        "/api/agent/trace/<plan_id>", "pvdb_agent_trace", _trace_endpoint, methods=["GET"]
    )
    app.add_url_rule(
        "/api/agent/export", "pvdb_agent_export", _export_endpoint, methods=["GET"]
    )
    app.add_url_rule(
        "/api/agent/classify_result/<job_id>", "pvdb_agent_classify_result",
        _classify_result_endpoint, methods=["GET"],
    )
    app.add_url_rule(
        "/api/agent/health", "pvdb_agent_health", _health_endpoint, methods=["GET"]
    )


__all__ = [
    "register_agent_routes",
    "route_intent",
    "extract_species",
    "extract_fasta",
    "load_config",
    "PLANNER_PROMPT",
    "PROMPT_SHA256",
    "PLANNER_VERSION",
]
