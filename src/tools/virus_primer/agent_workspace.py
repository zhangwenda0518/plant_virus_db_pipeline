# -*- coding: utf-8 -*-
"""Standalone Agent workspace: projects, conversations and message history.

Storage is SQLite, keyed by the shared platform owner identity
(``pvdb_sso`` signed account uid when logged in, otherwise the persistent
``pvdb_guest`` cookie).  Every read/write is scoped to the caller's owner key,
so users cannot list, read, rename or delete another account's history.

The existing ``/api/agent/chat`` and ``/api/agent/chat/stream`` endpoints
accept an optional ``conversation_id``; when present the server loads the
stored history before the turn and saves the user/assistant messages after
it, while the legacy client-supplied ``conversation`` list stays supported.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import sys
import threading
import time
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from flask import Response, jsonify, request

_MODULE_DIR = Path(__file__).resolve().parent
_TOOLS_DIR = _MODULE_DIR.parent.parent.parent / "src/web/tools"
if _TOOLS_DIR.is_dir() and str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))
try:
    import pvdb_sso as _pvdb_sso  # type: ignore
except Exception:  # pragma: no cover
    _pvdb_sso = None
try:
    from agent_uploads import (
        ensure_upload_schema, format_attachment_context, MAX_HISTORY_ATTACHMENT_CHARS,
    )
except Exception:  # pragma: no cover
    ensure_upload_schema = None  # type: ignore
    format_attachment_context = None  # type: ignore
    MAX_HISTORY_ATTACHMENT_CHARS = 6000

MAX_PROJECTS = 50
MAX_CONVERSATIONS_PER_PROJECT = 200
MAX_TITLE_CHARS = 120
MAX_DESCRIPTION_CHARS = 500
MAX_MESSAGE_CHARS = 200000
MAX_META_BYTES = 300000
DEFAULT_HISTORY_DAYS = 30.0
ID_RE = re.compile(r"^(?:prj|conv)_[0-9a-f]{8,40}$")
TOOL_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,60}$")
SKILL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,40}$")
MAX_SYSTEM_PROMPT_CHARS = 4000
MAX_EXAMPLE_QUESTIONS = 8
MAX_EXAMPLE_QUESTION_CHARS = 240

# Built-in project recipes. allowed_tools=None means the full registry; an
# explicit list is a server-side upper bound for every chat turn in the project.
RECIPES = {
    "general": {
        "key": "general", "title": "General research", "title_zh": "通用研究",
        "description": "Open-ended PVDB research with the full Agent tool surface.",
        "description_zh": "使用完整 Agent 工具面的开放式 PVDB 研究。",
        "allowed_tools": None, "default_skills": [], "system_prompt": "",
        "example_questions": [
            "Tell me about TYLCV and its hosts",
            "Compare two plant viruses using PVDB evidence",
            "Find diagnostic primers for a virus",
        ],
    },
    "virus_profile_qa": {
        "key": "virus_profile_qa", "stage": "core",
        "title": "Virus profile Q&A", "title_zh": "病毒档案问答",
        "description": "End-to-end virus profile: resolve name → curated profile + knowledge passages → cited brief.",
        "description_zh": "端到端病毒档案问答：名称解析 → 结构化档案 + 知识库段落 → 带引用简报。",
        "allowed_tools": [
            "resolve_virus_name", "virus_profile", "dataset_query", "get_record", "global_search",
            "aggregate_dataset", "cohort_report", "knowledge_search", "knowledge_query",
            "literature_fulltext", "search_diseases", "get_control_measures",
            "get_molecular_phylogeny", "get_structures", "get_sequence", "suggest_names",
            "pvdp_dictionary", "pvdp_dashboard", "export_task_result",
        ],
        "default_skills": ["plant-virus-db", "plant-virus-evidence"],
        "system_prompt": (
            "This is a virus-profile project. Resolve the name first, query the curated profile and "
            "knowledge passages, and answer only from returned evidence. Copy counts exactly with the "
            "dataset id and snapshot date; distinguish curated records from literature passages; an empty "
            "section means not found in this snapshot, not absence. The review card lists data/filters."),
        "example_questions": [
            "番茄黄化曲叶病毒（TYLCV）的宿主、传播介体和分布是什么？",
            "总结黄瓜花叶病毒（CMV）的基因组、症状与防治要点，并给出数据来源",
        ],
    },
    "dataset_compare": {
        "key": "dataset_compare", "stage": "core",
        "title": "Dataset comparison", "title_zh": "数据集比较",
        "description": "Compare two PVDP tables over a shared key using backend-computed counts.",
        "description_zh": "按共享主键比较两个 PVDP 数据集（后端统计 shared / left_only / right_only）。",
        "allowed_tools": [
            "pvdp_dictionary", "pvdp_dashboard", "api_catalog", "dataset_query",
            "aggregate_dataset", "cohort_report", "get_record", "get_structures",
            "export_task_result",
        ],
        "default_skills": ["plant-virus-db", "pvdp-result-audit"],
        "system_prompt": (
            "This is a dataset-comparison project. Use pvdp_dictionary / aggregate_dataset for all "
            "counts; report shared, left_only and right_only exactly as returned with dataset pair, keys, "
            "filters, denominator and snapshot. Never infer species from rows or compute percentages on a "
            "zero denominator; state limits and truncation."),
        "example_questions": [
            "比较 literature.papers 与 literature.curated 在 2020 年按 PMID 的重叠情况",
            "用 pvdp_dictionary 比较 reference.sequences 和 reference.complete 按 Accession 的覆盖",
        ],
    },
    "sequence_prescreen": {
        "key": "sequence_prescreen", "stage": "core",
        "title": "Sequence pre-screen", "title_zh": "序列初筛",
        "description": "FASTA statistics followed by a reference similarity search (screening, not diagnosis).",
        "description_zh": "FASTA 统计 + 参考库相似性检索的初筛流程（不是分类诊断）。",
        "allowed_tools": [
            "sequence_stats", "similarity_search", "get_similarity_result", "resolve_virus_name",
            "get_sequence", "list_analysis_tools", "plan_local_analysis", "local_browser_tool",
            "export_task_result",
        ],
        "default_skills": ["plant-virus-db", "plant-virus-workflow"],
        "system_prompt": (
            "This is a sequence pre-screen project. Start with deterministic sequence_stats, then "
            "similarity_search; report search_id/status and never invent hits while pending. Hits are "
            "screening evidence, not a taxonomic diagnosis; keep limits/truncation and links."),
        "example_questions": [
            "对这段 FASTA 做初筛：长度、GC、ORF，再做 BLAST 检索",
            "帮我看看这条序列可能是什么病毒，并列出最接近的参考序列",
        ],
    },
    "primer_design": {
        "key": "primer_design", "title": "Primer design", "title_zh": "引物设计",
        "description": "Sequence-grounded primer design with confirmation before submission.",
        "description_zh": "基于序列的引物设计，提交前必须确认。",
        "allowed_tools": [
            "resolve_virus_name", "get_sequence", "search_primers", "sequence_stats",
            "design_primers", "get_analysis_status", "get_analysis_result",
            "list_analyses", "export_task_result", "local_browser_tool",
        ],
        "default_skills": ["plant-virus-db", "plant-virus-workflow"],
        "system_prompt": (
            "This is a primer-design project. Resolve the target sequence first, show the "
            "sequence/evidence used, and never claim a design was submitted until the user "
            "confirms design_primers and the returned task status proves completion. Computational "
            "primers require wet-lab validation."),
        "example_questions": [
            "为 TYLCV 的 CP 基因设计 PCR 引物",
            "查一下这个病毒已有的检测引物",
            "解释这组引物的产物大小和 GC 含量",
        ],
    },
    "sequence_analysis": {
        "key": "sequence_analysis", "title": "Sequence analysis", "title_zh": "序列分析",
        "description": "Statistics, similarity, classification and task tracking for FASTA inputs.",
        "description_zh": "面向 FASTA 输入的统计、相似性、分类和任务跟踪。",
        "allowed_tools": [
            "resolve_virus_name", "get_sequence", "sequence_stats", "similarity_search",
            "get_similarity_result", "classify_contigs", "submit_analysis", "cancel_analysis",
            "get_analysis_status", "get_analysis_result", "get_analysis_events",
            "list_analysis_tools", "plan_local_analysis", "export_task_result",
            "local_browser_tool",
        ],
        "default_skills": ["plant-virus-db", "plant-virus-workflow"],
        "system_prompt": (
            "This is a sequence-analysis project. Start with deterministic sequence_stats when "
            "possible, report limits/truncation, and keep task IDs/result links for every "
            "asynchronous job. Similarity hits are screening evidence, not a diagnosis."),
        "example_questions": [
            "分析这段 FASTA 的长度、GC 和 ORF",
            "对这段序列做相似性检索并解释命中",
            "用 end_to_end 流程分析这段 FASTA",
        ],
    },
    "literature_review": {
        "key": "literature_review", "title": "Literature & evidence review", "title_zh": "文献与证据调研",
        "description": "Evidence-tiered virus briefs, comparisons and cited literature synthesis.",
        "description_zh": "按证据等级整理病毒简报、比较和带引用的文献综述。",
        "allowed_tools": [
            "pvdp_dictionary", "pvdp_dashboard", "pvdp_output_guide",
            "resolve_virus_name", "virus_profile", "dataset_query", "global_search",
            "get_record", "aggregate_dataset", "cohort_report", "knowledge_query",
            "knowledge_search", "literature_fulltext",
            "search_diseases", "get_control_measures", "get_molecular_phylogeny",
            "export_task_result",
            "pubmed_search", "pubmed_fetch", "europepmc_search", "crossref_get_work",
            "openalex_search_works", "openalex_get_work", "openalex_citations",
            "openalex_references", "openalex_venue_info", "openalex_search_authors",
            "openalex_get_author", "arxiv_search", "arxiv_get_papers",
        ],
        "default_skills": ["plant-virus-evidence", "wisp-literature-review", "pvdp-result-audit"],
        "system_prompt": (
            "This is an evidence/literature project. Distinguish curated records, GenBank rows, "
            "literature mentions and predictions; cite dataset/tool, count and snapshot date, and "
            "never turn a mention into a confirmed association."),
        "example_questions": [
            "写一份 TYLCV 的证据分级简报",
            "比较两个病毒的宿主范围和证据来源",
            "总结某个病毒病害的文献证据",
        ],
    },
    "readonly_audit": {
        "key": "readonly_audit", "title": "Read-only metadata audit", "title_zh": "只读元数据审计",
        "description": "Query and verify PVDP metadata without changing records or jobs.",
        "description_zh": "核对 PVDP 数据字典、统计口径与工具输出，不修改记录或任务。",
        "allowed_tools": [
            "pvdp_dictionary", "pvdp_dashboard", "pvdp_output_guide",
            "api_catalog", "dataset_query", "get_record", "fetch_document", "global_search",
            "resolve_virus_name", "virus_profile", "get_sequence", "aggregate_dataset",
            "cohort_report", "get_structures", "similarity_search", "get_similarity_result",
            "suggest_names", "search_primers", "search_diseases", "get_control_measures",
            "get_molecular_phylogeny", "sequence_stats", "knowledge_query",
            "knowledge_search", "literature_fulltext",
            "docking_catalog", "sra_query", "list_analysis_tools", "plan_local_analysis",
            "get_analysis_status", "get_analysis_result", "wait_for_analysis",
            "get_analysis_events", "list_analyses", "export_task_result",
            "sra_summary", "sra_candidates", "sra_triples", "sra_taxon_search",
            "serratus_query", "serratus_sequence",
        ],
        "default_skills": ["plant-virus-db", "plant-virus-evidence"],
        "system_prompt": (
            "This is a strictly read-only metadata audit project. Never submit, cancel, delete "
            "or modify records, tasks or files. Only use the server-provided read-only tools; "
            "cite dataset/tool, snapshot date and counts for every number."),
        "example_questions": [
            "核对 TYLCV 的分类、宿主和序列统计并给出证据快照",
            "只读检查 PVDB 元数据的覆盖情况和缺失字段",
            "比较两个病毒的宿主记录，不修改任何元数据",
        ],
    },
    "local_wasm": {
        "key": "local_wasm", "title": "Browser-local WASM tools", "title_zh": "浏览器本地 WASM 工具",
        "description": "Prepare SDT/Phylo/Consensus/WALRUS/Docking jobs in the browser workspace.",
        "description_zh": "在浏览器工作区准备 SDT/Phylo/Consensus/WALRUS/Docking 任务。",
        "allowed_tools": [
            "local_browser_tool", "list_analysis_tools", "plan_local_analysis",
            "sequence_stats", "get_sequence", "get_analysis_status", "get_analysis_result",
        ],
        "default_skills": ["plant-virus-workflow"],
        "system_prompt": (
            "This project is for browser-local tools. Use local_browser_tool to prepare a request; "
            "the server never executes the WASM tool. Tell the user to run it from the browser "
            "workbench and never claim a local result until the browser task reports it."),
        "example_questions": [
            "用 SDT 分析这段 FASTA",
            "用 Phylogeny & Synteny 建树",
            "准备一个 Consensus 或 Docking 本地任务",
        ],
    },
}


def list_recipes():
    recipes = [dict(v) for v in RECIPES.values()]
    if str(os.environ.get("PVDB_AGENT_CORE_FLOWS_ONLY", "")).strip().lower() in (
            "1", "true", "yes", "on"):
        recipes = [r for r in recipes if r.get("stage") == "core"]
    return recipes


def get_recipe(key):
    return RECIPES.get(str(key or "").strip().lower())


def _now() -> float:
    return time.time()


def _event_retention_limits():
    """Per-conversation session-event retention (count and total bytes)."""
    def _int(name, default):
        raw = str(os.environ.get(name, "") or "").strip()
        try:
            value = int(raw)
        except (TypeError, ValueError):
            return default
        return value if value > 0 else default
    return (_int("PVDB_AGENT_EVENT_MAX_EVENTS", 4000),
            _int("PVDB_AGENT_EVENT_MAX_BYTES", 20 * 1024 * 1024))


def _owner_key(owner: str) -> str:
    return hashlib.sha256(str(owner or "web_anonymous").encode("utf-8", "replace")).hexdigest()[:32]


class WorkspaceError(Exception):
    def __init__(self, message: str, status: int = 400, code: str = "invalid_request"):
        super().__init__(message)
        self.message = message
        self.status = int(status)
        self.code = code


def derive_title(text: str, limit: int = 60) -> str:
    clean = re.sub(r"\s+", " ", str(text or "").replace("\r", " ").replace("\n", " ")).strip()
    clean = clean.lstrip("#>*- ").strip()
    if not clean:
        return "New conversation"
    return clean[:limit] + ("…" if len(clean) > limit else "")


class WorkspaceStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self._connect() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS agent_projects ("
                "id TEXT PRIMARY KEY, owner_key TEXT NOT NULL, title TEXT NOT NULL, "
                "description TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL, "
                "updated_at REAL NOT NULL, archived INTEGER NOT NULL DEFAULT 0)"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS agent_conversations ("
                "id TEXT PRIMARY KEY, project_id TEXT NOT NULL, owner_key TEXT NOT NULL, "
                "title TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL, "
                "archived INTEGER NOT NULL DEFAULT 0)"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS agent_messages ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id TEXT NOT NULL, "
                "owner_key TEXT NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL, "
                "meta_json TEXT NOT NULL DEFAULT '{}', created_at REAL NOT NULL)"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS agent_session_events ("
                "conversation_id TEXT NOT NULL, owner_key TEXT NOT NULL, seq INTEGER NOT NULL, "
                "type TEXT NOT NULL, data_json TEXT NOT NULL DEFAULT '{}', created_at REAL NOT NULL, "
                "PRIMARY KEY(conversation_id, seq))"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS agent_plan_state ("
                "conversation_id TEXT NOT NULL, owner_key TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 0, "
                "status TEXT NOT NULL DEFAULT 'idle', plan_text TEXT NOT NULL DEFAULT '', updated_at REAL NOT NULL, "
                "PRIMARY KEY(conversation_id, owner_key))"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS agent_turn_inbox ("
                "id TEXT PRIMARY KEY, owner_key TEXT NOT NULL, "
                "conversation_id TEXT NOT NULL DEFAULT '', request_id TEXT NOT NULL, "
                "kind TEXT NOT NULL DEFAULT 'chat', status TEXT NOT NULL DEFAULT 'running', "
                "lease_until REAL NOT NULL DEFAULT 0, result_json TEXT NOT NULL DEFAULT '', "
                "error TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL, updated_at REAL NOT NULL, "
                "UNIQUE(owner_key, request_id))"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_agent_turn_inbox_owner "
                "ON agent_turn_inbox(owner_key, updated_at)"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS agent_conversation_locks ("
                "owner_key TEXT NOT NULL, conversation_id TEXT NOT NULL, "
                "request_id TEXT NOT NULL, lease_until REAL NOT NULL, updated_at REAL NOT NULL, "
                "PRIMARY KEY(owner_key, conversation_id))"
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_session_events_conv ON agent_session_events(conversation_id, seq)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_projects_owner ON agent_projects(owner_key, updated_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_convs_owner ON agent_conversations(owner_key, project_id, updated_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_msgs_conv ON agent_messages(conversation_id, id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_msgs_owner ON agent_messages(owner_key, created_at)")
            if ensure_upload_schema is not None:
                ensure_upload_schema(conn)
            # Forward-compatible project recipe columns (existing deployments
            # already have the base tables from the first workspace release).
            cols = {r[1] for r in conn.execute("PRAGMA table_info(agent_projects)")}
            for name, ddl in (
                ("recipe_key", "TEXT NOT NULL DEFAULT ''"),
                ("system_prompt", "TEXT NOT NULL DEFAULT ''"),
                ("allowed_tools_json", "TEXT NOT NULL DEFAULT 'null'"),
                ("default_skills_json", "TEXT NOT NULL DEFAULT '[]'"),
                ("example_questions_json", "TEXT NOT NULL DEFAULT '[]'"),
            ):
                if name not in cols:
                    conn.execute("ALTER TABLE agent_projects ADD COLUMN %s %s" % (name, ddl))
            # Rolling context summary: older turns are summarized once and the
            # watermark (highest summarized message id) is persisted so later
            # turns do not re-summarize the same history every time.
            conv_cols = {r[1] for r in conn.execute("PRAGMA table_info(agent_conversations)")}
            for name, ddl in (
                ("context_summary", "TEXT NOT NULL DEFAULT ''"),
                ("context_summary_upto", "INTEGER NOT NULL DEFAULT 0"),
            ):
                if name not in conv_cols:
                    conn.execute("ALTER TABLE agent_conversations ADD COLUMN %s %s" % (name, ddl))

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=10000")
        try:
            conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.DatabaseError:
            pass
        return conn

    # ------------------------------------------------------------------ projects
    @staticmethod
    def _json_list(value, default=None):
        try:
            parsed = json.loads(value) if value else default
        except (TypeError, ValueError):
            parsed = default
        return parsed

    @classmethod
    def _project_row(cls, row: sqlite3.Row) -> Dict[str, Any]:
        keys = set(row.keys())
        allowed = cls._json_list(row["allowed_tools_json"], None) if "allowed_tools_json" in keys else None
        skills = cls._json_list(row["default_skills_json"], []) if "default_skills_json" in keys else []
        examples = cls._json_list(row["example_questions_json"], []) if "example_questions_json" in keys else []
        return {
            "id": row["id"],
            "title": row["title"],
            "description": row["description"] or "",
            "created_at": float(row["created_at"] or 0),
            "updated_at": float(row["updated_at"] or 0),
            "archived": bool(row["archived"]),
            "recipe_key": (row["recipe_key"] if "recipe_key" in keys else "") or "general",
            "system_prompt": (row["system_prompt"] if "system_prompt" in keys else "") or "",
            "allowed_tools": allowed if isinstance(allowed, list) else None,
            "default_skills": skills if isinstance(skills, list) else [],
            "example_questions": examples if isinstance(examples, list) else [],
        }

    def list_projects(self, owner: str) -> List[Dict[str, Any]]:
        key = _owner_key(owner)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT p.*, (SELECT COUNT(*) FROM agent_conversations c "
                "WHERE c.project_id=p.id AND c.owner_key=p.owner_key AND c.archived=0) AS conversation_count "
                "FROM agent_projects p WHERE p.owner_key=? AND p.archived=0 "
                "ORDER BY p.updated_at DESC, p.created_at DESC", (key,)).fetchall()
        out = []
        for row in rows:
            item = self._project_row(row)
            item["conversation_count"] = int(row["conversation_count"] or 0)
            out.append(item)
        return out

    def project_belongs(self, owner: str, project_id: str) -> bool:
        key = _owner_key(owner)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM agent_projects WHERE id=? AND owner_key=? AND archived=0",
                (str(project_id), key)).fetchone()
        return row is not None

    def create_project(self, owner: str, title: str = "New project", description: str = "",
                       *, recipe_key: str = "general", system_prompt: str = "",
                       allowed_tools=None, default_skills=None, example_questions=None) -> Dict[str, Any]:
        key = _owner_key(owner)
        title = str(title or "").strip()[:MAX_TITLE_CHARS] or "New project"
        description = str(description or "").strip()[:MAX_DESCRIPTION_CHARS]
        recipe_key = str(recipe_key or "general").strip().lower() or "general"
        system_prompt = str(system_prompt or "")[:MAX_SYSTEM_PROMPT_CHARS]
        allowed_json = json.dumps(allowed_tools if allowed_tools is None else list(allowed_tools), ensure_ascii=False)
        skills_json = json.dumps(list(default_skills or []), ensure_ascii=False)
        examples_json = json.dumps(list(example_questions or []), ensure_ascii=False)
        pid = "prj_" + uuid.uuid4().hex
        now = _now()
        with self._lock, self._connect() as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM agent_projects WHERE owner_key=? AND archived=0", (key,)).fetchone()[0]
            if int(count or 0) >= MAX_PROJECTS:
                raise WorkspaceError("project limit reached (max %d)" % MAX_PROJECTS, 409, "limit_reached")
            conn.execute(
                "INSERT INTO agent_projects(id,owner_key,title,description,created_at,updated_at,archived,"
                "recipe_key,system_prompt,allowed_tools_json,default_skills_json,example_questions_json) "
                "VALUES(?,?,?,?,?,?,0,?,?,?,?,?)",
                (pid, key, title, description, now, now, recipe_key, system_prompt,
                 allowed_json, skills_json, examples_json))
        return {"id": pid, "title": title, "description": description,
                "created_at": now, "updated_at": now, "archived": False, "conversation_count": 0,
                "recipe_key": recipe_key, "system_prompt": system_prompt,
                "allowed_tools": allowed_tools if allowed_tools is None else list(allowed_tools),
                "default_skills": list(default_skills or []),
                "example_questions": list(example_questions or [])}

    def ensure_default_project(self, owner: str) -> Dict[str, Any]:
        projects = self.list_projects(owner)
        if projects:
            return projects[0]
        return self.create_project(owner, "Default Project", "")

    def get_project(self, owner: str, project_id: str) -> Dict[str, Any]:
        key = _owner_key(owner)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_projects WHERE id=? AND owner_key=? AND archived=0",
                (str(project_id), key)).fetchone()
        if row is None:
            raise WorkspaceError("project not found", 404, "not_found")
        return self._project_row(row)

    def update_project(self, owner: str, project_id: str, patch: Dict[str, Any]) -> Dict[str, Any]:
        key = _owner_key(owner)
        if not isinstance(patch, dict):
            raise WorkspaceError("JSON object is required")
        fields = []
        values: List[Any] = []
        if "title" in patch:
            title = str(patch.get("title") or "").strip()[:MAX_TITLE_CHARS]
            if not title:
                raise WorkspaceError("title must not be empty")
            fields.append("title=?")
            values.append(title)
        if "description" in patch:
            fields.append("description=?")
            values.append(str(patch.get("description") or "").strip()[:MAX_DESCRIPTION_CHARS])
        if "archived" in patch:
            fields.append("archived=?")
            values.append(1 if patch.get("archived") else 0)
        if "recipe_key" in patch:
            fields.append("recipe_key=?")
            values.append(str(patch.get("recipe_key") or "general").strip().lower() or "general")
        if "system_prompt" in patch:
            fields.append("system_prompt=?")
            values.append(str(patch.get("system_prompt") or "")[:MAX_SYSTEM_PROMPT_CHARS])
        if "allowed_tools" in patch:
            value = patch.get("allowed_tools")
            if value is not None and not isinstance(value, list):
                raise WorkspaceError("allowed_tools must be a list or null")
            fields.append("allowed_tools_json=?")
            values.append(json.dumps(value, ensure_ascii=False))
        if "default_skills" in patch:
            value = patch.get("default_skills") or []
            if not isinstance(value, list):
                raise WorkspaceError("default_skills must be a list")
            fields.append("default_skills_json=?")
            values.append(json.dumps(value, ensure_ascii=False))
        if "example_questions" in patch:
            value = patch.get("example_questions") or []
            if not isinstance(value, list):
                raise WorkspaceError("example_questions must be a list")
            fields.append("example_questions_json=?")
            values.append(json.dumps(value, ensure_ascii=False))
        if not fields:
            return self.get_project(owner, project_id)
        fields.append("updated_at=?")
        values.append(_now())
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM agent_projects WHERE id=? AND owner_key=?",
                (str(project_id), key)).fetchone()
            if row is None:
                raise WorkspaceError("project not found", 404, "not_found")
            conn.execute("UPDATE agent_projects SET %s WHERE id=? AND owner_key=?" % ", ".join(fields),
                         tuple(values) + (str(project_id), key))
        return self.get_project(owner, project_id)

    def delete_project(self, owner: str, project_id: str) -> Dict[str, Any]:
        key = _owner_key(owner)
        pid = str(project_id)
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT id FROM agent_projects WHERE id=? AND owner_key=?", (pid, key)).fetchone()
            if row is None:
                raise WorkspaceError("project not found", 404, "not_found")
            conv_ids = [r[0] for r in conn.execute(
                "SELECT id FROM agent_conversations WHERE project_id=? AND owner_key=?", (pid, key)).fetchall()]
            deleted_messages = 0
            for cid in conv_ids:
                cur = conn.execute(
                    "DELETE FROM agent_messages WHERE conversation_id=? AND owner_key=?", (cid, key))
                deleted_messages += max(0, cur.rowcount)
                conn.execute(
                    "DELETE FROM agent_session_events WHERE conversation_id=? AND owner_key=?", (cid, key))
                conn.execute(
                    "DELETE FROM agent_plan_state WHERE conversation_id=? AND owner_key=?", (cid, key))
            cur = conn.execute(
                "DELETE FROM agent_conversations WHERE project_id=? AND owner_key=?", (pid, key))
            deleted_convs = max(0, cur.rowcount)
            try:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS artifact_reviews(file_id TEXT PRIMARY KEY, checked INTEGER, state TEXT, changes TEXT)")
                conn.execute(
                    "DELETE FROM artifact_reviews WHERE file_id IN "
                    "(SELECT id FROM agent_artifacts WHERE owner_key=? AND project_id=?)",
                    (key, pid))
            except sqlite3.Error:
                pass
            conn.execute("DELETE FROM agent_projects WHERE id=? AND owner_key=?", (pid, key))
        return {"deleted": True, "project_id": pid, "deleted_conversations": deleted_convs,
                "deleted_messages": deleted_messages}

    # ------------------------------------------------------------ conversations
    @staticmethod
    def _conv_row(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "title": row["title"],
            "created_at": float(row["created_at"] or 0),
            "updated_at": float(row["updated_at"] or 0),
            "archived": bool(row["archived"]),
        }

    def list_conversations(self, owner: str, project_id: str) -> List[Dict[str, Any]]:
        key = _owner_key(owner)
        pid = str(project_id)
        if not self.project_belongs(owner, pid):
            raise WorkspaceError("project not found", 404, "not_found")
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT c.*, (SELECT COUNT(*) FROM agent_messages m WHERE m.conversation_id=c.id) AS message_count, "
                "(SELECT content FROM agent_messages m WHERE m.conversation_id=c.id ORDER BY m.id DESC LIMIT 1) AS last_message "
                "FROM agent_conversations c WHERE c.owner_key=? AND c.project_id=? AND c.archived=0 "
                "ORDER BY c.updated_at DESC, c.created_at DESC", (key, pid)).fetchall()
            tool_counts: Dict[str, int] = {}
            ids = [str(row["id"]) for row in rows][:500]
            if ids:
                placeholders = ",".join("?" for _ in ids)
                try:
                    # JSON1 keeps this O(messages) inside SQLite without parsing
                    # every stored presentation/meta blob in Python.
                    count_rows = conn.execute(
                        "SELECT conversation_id, COALESCE(SUM(CASE WHEN json_valid(meta_json) THEN "
                        "CAST(COALESCE(json_extract(meta_json, '$.tool_calls'), "
                        "CASE WHEN json_type(meta_json, '$.steps')='array' "
                        "THEN json_array_length(meta_json, '$.steps') ELSE 0 END) AS INTEGER) "
                        "ELSE 0 END), 0) AS n FROM agent_messages "
                        "WHERE owner_key=? AND role='assistant' AND conversation_id IN (%s) "
                        "GROUP BY conversation_id" % placeholders, [key] + ids).fetchall()
                    for count_row in count_rows:
                        tool_counts[str(count_row["conversation_id"])] = max(0, int(count_row["n"] or 0))
                except sqlite3.Error:
                    meta_rows = conn.execute(
                        "SELECT conversation_id, meta_json FROM agent_messages "
                        "WHERE owner_key=? AND role='assistant' AND conversation_id IN (%s)" % placeholders,
                        [key] + ids).fetchall()
                    for meta_row in meta_rows:
                        try:
                            meta = json.loads(meta_row["meta_json"] or "{}")
                        except (TypeError, ValueError):
                            meta = {}
                        if not isinstance(meta, dict):
                            continue
                        count = meta.get("tool_calls")
                        if count is None:
                            steps = meta.get("steps")
                            count = len(steps) if isinstance(steps, list) else 0
                        try:
                            count = int(count or 0)
                        except (TypeError, ValueError):
                            count = 0
                        cid = str(meta_row["conversation_id"])
                        tool_counts[cid] = tool_counts.get(cid, 0) + max(0, count)
        out = []
        for row in rows:
            item = self._conv_row(row)
            item["message_count"] = int(row["message_count"] or 0)
            item["last_message"] = str(row["last_message"] or "")[:160]
            item["tool_call_count"] = int(tool_counts.get(str(row["id"]), 0))
            out.append(item)
        return out

    def search_messages(self, owner: str, project_id: str, query: str,
                        limit: int = 40) -> List[Dict[str, Any]]:
        key = _owner_key(owner)
        pid = str(project_id)
        if not self.project_belongs(owner, pid):
            raise WorkspaceError("project not found", 404, "not_found")
        q = str(query or "").strip()
        if not q or len(q) > 100:
            return []
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = "%" + escaped + "%"
        safe_limit = max(1, min(100, int(limit or 40)))
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT m.id, m.conversation_id, m.role, m.content, m.created_at, c.title "
                "FROM agent_messages m JOIN agent_conversations c "
                "ON c.id=m.conversation_id AND c.owner_key=m.owner_key "
                "WHERE m.owner_key=? AND c.project_id=? AND c.archived=0 "
                "AND m.content LIKE ? ESCAPE '\\' ORDER BY m.id DESC LIMIT ?",
                (key, pid, like, safe_limit)).fetchall()
        out: List[Dict[str, Any]] = []
        needle = q.casefold()
        for row in rows:
            content = str(row["content"] or "")
            pos = content.casefold().find(needle)
            if pos < 0:
                start, end = 0, min(len(content), 160)
            else:
                start = max(0, pos - 55)
                end = min(len(content), pos + len(q) + 120)
            snippet = ("…" if start > 0 else "") + content[start:end] + ("…" if end < len(content) else "")
            out.append({
                "conversation_id": row["conversation_id"],
                "title": row["title"] or "New conversation",
                "message_id": int(row["id"]),
                "role": row["role"],
                "snippet": snippet,
                "created_at": float(row["created_at"] or 0),
            })
        return out

    def create_conversation(self, owner: str, project_id: Optional[str] = None,
                            title: Optional[str] = None) -> Dict[str, Any]:
        key = _owner_key(owner)
        if project_id:
            if not self.project_belongs(owner, str(project_id)):
                raise WorkspaceError("project not found", 404, "not_found")
            pid = str(project_id)
        else:
            pid = self.ensure_default_project(owner)["id"]
        title_value = str(title or "").strip()[:MAX_TITLE_CHARS] or "New conversation"
        cid = "conv_" + uuid.uuid4().hex
        now = _now()
        with self._lock, self._connect() as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM agent_conversations WHERE owner_key=? AND project_id=? AND archived=0",
                (key, pid)).fetchone()[0]
            if int(count or 0) >= MAX_CONVERSATIONS_PER_PROJECT:
                raise WorkspaceError("conversation limit reached for this project", 409, "limit_reached")
            conn.execute(
                "INSERT INTO agent_conversations(id,project_id,owner_key,title,created_at,updated_at,archived) "
                "VALUES(?,?,?,?,?,?,0)", (cid, pid, key, title_value, now, now))
            conn.execute("UPDATE agent_projects SET updated_at=? WHERE id=? AND owner_key=?", (now, pid, key))
        return {"id": cid, "project_id": pid, "title": title_value,
                "created_at": now, "updated_at": now, "archived": False,
                "message_count": 0, "last_message": ""}

    def get_conversation(self, owner: str, conversation_id: str) -> Dict[str, Any]:
        key = _owner_key(owner)
        cid = str(conversation_id)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT c.*, p.title AS project_title FROM agent_conversations c "
                "JOIN agent_projects p ON p.id=c.project_id AND p.owner_key=c.owner_key "
                "WHERE c.id=? AND c.owner_key=? AND c.archived=0", (cid, key)).fetchone()
        if row is None:
            raise WorkspaceError("conversation not found", 404, "not_found")
        item = self._conv_row(row)
        item["project_title"] = row["project_title"]
        return item

    def get_conversation_detail(self, owner: str, conversation_id: str) -> Dict[str, Any]:
        key = _owner_key(owner)
        conv = self.get_conversation(owner, conversation_id)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, role, content, meta_json, created_at FROM agent_messages "
                "WHERE conversation_id=? AND owner_key=? ORDER BY id ASC", (str(conversation_id), key)).fetchall()
        messages = []
        for row in rows:
            try:
                meta = json.loads(row["meta_json"] or "{}")
            except ValueError:
                meta = {}
            if not isinstance(meta, dict):
                meta = {}
            messages.append({
                "id": int(row["id"]),
                "role": row["role"],
                "content": row["content"] or "",
                "meta": meta,
                "created_at": float(row["created_at"] or 0),
            })
        conv["messages"] = messages
        return conv

    def append_session_events(self, owner: str, conversation_id: str,
                              events: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Append turn events to a conversation's event log (monotonic seq)."""
        key = _owner_key(owner)
        cid = str(conversation_id)
        if not isinstance(events, list) or not events:
            return {"appended": 0, "last_seq": 0}
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM agent_conversations WHERE id=? AND owner_key=? AND archived=0",
                (cid, key)).fetchone()
            if row is None:
                raise WorkspaceError("conversation not found", 404, "not_found")
            last = conn.execute(
                "SELECT COALESCE(MAX(seq), 0) FROM agent_session_events WHERE conversation_id=? AND owner_key=?",
                (cid, key)).fetchone()[0]
            seq = int(last or 0)
            appended = 0
            for item in events:
                if not isinstance(item, dict):
                    continue
                seq += 1
                etype = str(item.get("type") or "unknown")[:120]
                data = item.get("data") if isinstance(item.get("data"), dict) else {}
                raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)
                if len(raw) > 500000:
                    raw = json.dumps({
                        "truncated": True,
                        "original_chars": len(raw),
                        "preview": raw[:480000],
                    }, ensure_ascii=False, separators=(",", ":"))
                created = item.get("time")
                try:
                    created = float(created)
                except (TypeError, ValueError):
                    created = _now()
                conn.execute(
                    "INSERT INTO agent_session_events(conversation_id,owner_key,seq,type,data_json,created_at) "
                    "VALUES(?,?,?,?,?,?)", (cid, key, seq, etype, raw, created))
                appended += 1
            if appended:
                max_events, max_bytes = _event_retention_limits()
                rows = conn.execute(
                    "SELECT seq, length(data_json) AS n FROM agent_session_events "
                    "WHERE conversation_id=? AND owner_key=? ORDER BY seq DESC",
                    (cid, key)).fetchall()
                kept = []
                total = 0
                for idx, row in enumerate(rows):
                    if idx >= max_events:
                        break
                    size = int(row["n"] or 0)
                    if kept and total + size > max_bytes:
                        break
                    kept.append(int(row["seq"]))
                    total += size
                if kept and len(kept) < len(rows):
                    cutoff = min(kept)
                    conn.execute(
                        "DELETE FROM agent_session_events WHERE conversation_id=? AND owner_key=? AND seq<?",
                        (cid, key, cutoff))
                conn.execute("UPDATE agent_conversations SET updated_at=? WHERE id=? AND owner_key=?",
                             (_now(), cid, key))
        return {"appended": appended, "last_seq": seq}

    def list_session_events(self, owner: str, conversation_id: str,
                            after_seq: int = 0, limit: int = 2000) -> List[Dict[str, Any]]:
        """Read a conversation's append-only turn event log."""
        key = _owner_key(owner)
        cid = str(conversation_id)
        try:
            after = max(0, int(after_seq or 0))
        except (TypeError, ValueError):
            after = 0
        limit = max(1, min(5000, int(limit or 2000)))
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM agent_conversations WHERE id=? AND owner_key=?",
                (cid, key)).fetchone()
            if row is None:
                raise WorkspaceError("conversation not found", 404, "not_found")
            rows = conn.execute(
                "SELECT seq,type,data_json,created_at FROM agent_session_events "
                "WHERE conversation_id=? AND owner_key=? AND seq>? ORDER BY seq ASC LIMIT ?",
                (cid, key, after, limit)).fetchall()
        out: List[Dict[str, Any]] = []
        for item in rows:
            try:
                data = json.loads(item["data_json"] or "{}")
            except (TypeError, ValueError):
                data = {}
            out.append({
                "seq": int(item["seq"]),
                "type": item["type"],
                "time": float(item["created_at"] or 0),
                "data": data if isinstance(data, dict) else {},
            })
        return out

    def get_plan_state(self, owner: str, conversation_id: str) -> Dict[str, Any]:
        key = _owner_key(owner)
        cid = str(conversation_id)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT active,status,plan_text,updated_at FROM agent_plan_state "
                "WHERE conversation_id=? AND owner_key=?", (cid, key)).fetchone()
        if row is None:
            return {"active": False, "status": "idle", "plan_text": "", "updated_at": 0.0}
        return {
            "active": bool(row["active"]),
            "status": str(row["status"] or "idle"),
            "plan_text": str(row["plan_text"] or ""),
            "updated_at": float(row["updated_at"] or 0),
        }

    def set_plan_state(self, owner: str, conversation_id: str, *,
                       active: Optional[bool] = None,
                       status: Optional[str] = None,
                       plan_text: Optional[str] = None) -> Dict[str, Any]:
        key = _owner_key(owner)
        cid = str(conversation_id)
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM agent_conversations WHERE id=? AND owner_key=? AND archived=0",
                (cid, key)).fetchone()
            if row is None:
                raise WorkspaceError("conversation not found", 404, "not_found")
            current = conn.execute(
                "SELECT active,status,plan_text FROM agent_plan_state WHERE conversation_id=? AND owner_key=?",
                (cid, key)).fetchone()
            cur_active = bool(current["active"]) if current else False
            cur_status = str(current["status"] or "idle") if current else "idle"
            cur_plan = str(current["plan_text"] or "") if current else ""
            new_active = cur_active if active is None else bool(active)
            new_status = cur_status if status is None else str(status)[:32]
            new_plan = cur_plan if plan_text is None else str(plan_text)[:12000]
            conn.execute(
                "INSERT INTO agent_plan_state(conversation_id,owner_key,active,status,plan_text,updated_at) "
                "VALUES(?,?,?,?,?,?) ON CONFLICT(conversation_id,owner_key) DO UPDATE SET "
                "active=excluded.active,status=excluded.status,plan_text=excluded.plan_text,"
                "updated_at=excluded.updated_at",
                (cid, key, 1 if new_active else 0, new_status, new_plan, _now()))
        return {"active": new_active, "status": new_status, "plan_text": new_plan,
                "updated_at": _now()}

    def update_conversation(self, owner: str, conversation_id: str, patch: Dict[str, Any]) -> Dict[str, Any]:
        key = _owner_key(owner)
        if not isinstance(patch, dict):
            raise WorkspaceError("JSON object is required")
        fields = []
        values: List[Any] = []
        if "title" in patch:
            title = str(patch.get("title") or "").strip()[:MAX_TITLE_CHARS]
            if not title:
                raise WorkspaceError("title must not be empty")
            fields.append("title=?")
            values.append(title)
        if "project_id" in patch:
            new_pid = str(patch.get("project_id") or "")
            if not self.project_belongs(owner, new_pid):
                raise WorkspaceError("project not found", 404, "not_found")
            fields.append("project_id=?")
            values.append(new_pid)
        if "archived" in patch:
            fields.append("archived=?")
            values.append(1 if patch.get("archived") else 0)
        if not fields:
            return self.get_conversation(owner, conversation_id)
        fields.append("updated_at=?")
        values.append(_now())
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT project_id FROM agent_conversations WHERE id=? AND owner_key=?",
                (str(conversation_id), key)).fetchone()
            if row is None:
                raise WorkspaceError("conversation not found", 404, "not_found")
            old_pid = row["project_id"]
            conn.execute("UPDATE agent_conversations SET %s WHERE id=? AND owner_key=?" % ", ".join(fields),
                         tuple(values) + (str(conversation_id), key))
            if "project_id" in patch:
                conn.execute("UPDATE agent_projects SET updated_at=? WHERE id=? AND owner_key=?",
                             (_now(), old_pid, key))
                conn.execute("UPDATE agent_projects SET updated_at=? WHERE id=? AND owner_key=?",
                             (_now(), str(patch["project_id"]), key))
        return self.get_conversation(owner, conversation_id)

    def delete_conversation(self, owner: str, conversation_id: str) -> Dict[str, Any]:
        key = _owner_key(owner)
        cid = str(conversation_id)
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT project_id FROM agent_conversations WHERE id=? AND owner_key=?", (cid, key)).fetchone()
            if row is None:
                raise WorkspaceError("conversation not found", 404, "not_found")
            cur = conn.execute(
                "DELETE FROM agent_messages WHERE conversation_id=? AND owner_key=?", (cid, key))
            deleted_messages = max(0, cur.rowcount)
            conn.execute(
                "DELETE FROM agent_session_events WHERE conversation_id=? AND owner_key=?", (cid, key))
            conn.execute(
                "DELETE FROM agent_plan_state WHERE conversation_id=? AND owner_key=?", (cid, key))
            conn.execute("DELETE FROM agent_conversations WHERE id=? AND owner_key=?", (cid, key))
            conn.execute("UPDATE agent_projects SET updated_at=? WHERE id=? AND owner_key=?",
                         (_now(), row["project_id"], key))
        return {"deleted": True, "conversation_id": cid, "deleted_messages": deleted_messages}

    # --------------------------------------------------------------- messages
    @staticmethod
    def _compact_attachments(att: Any) -> Any:
        """Safe bounded summary that preserves attachment truthiness for review privacy."""
        if not att:
            return [] if isinstance(att, list) else bool(att)
        if isinstance(att, list):
            out: List[Dict[str, Any]] = []
            for item in att[:8]:
                if isinstance(item, dict):
                    entry: Dict[str, Any] = {}
                    for key in ("id", "filename", "ext", "kind"):
                        if item.get(key) is not None:
                            entry[key] = str(item.get(key))[:160]
                    if isinstance(item.get("size"), int):
                        entry["size"] = item["size"]
                    if "truncated" in item:
                        entry["truncated"] = bool(item.get("truncated"))
                    out.append(entry)
                elif item is not None:
                    out.append(str(item)[:160])
            return out or [{"count": len(att)}]
        return True

    @staticmethod
    def _trim_meta(meta: Optional[Dict[str, Any]]) -> str:
        if not isinstance(meta, dict):
            return "{}"
        raw = json.dumps(meta, ensure_ascii=False, separators=(",", ":"), default=str)
        if len(raw.encode("utf-8", "replace")) <= MAX_META_BYTES:
            return raw
        slim: Dict[str, Any] = {}
        for k in ("stopped", "tool_calls", "tool_errors", "tool_calls_dropped",
                  "tool_call_limits", "context", "skills_used", "allowed_tools",
                  "provider_kind", "provider_id", "model", "model_label", "requested_model",
                  "answer_mode", "recipe_key", "project_id", "workflow_run_id", "workflow_key",
                  "verification", "finish_reason", "truncated", "retry_count", "model_params",
                  "registry_version", "pending_calls", "empty_response",
                  "mode", "solution_memory_used", "request_id", "trace_id",
                  "corpus_version", "index_build_time", "answer_status",
                  "domain_gate", "use_verification", "pending_confirmations",
                  "retrieval_trace", "citation_map", "token_usage",
                  "claims", "conflicts", "verification_summary"):
            if k in meta:
                slim[k] = meta.get(k)
        deep = meta.get("deep_analysis")
        if isinstance(deep, dict):
            slim["deep_analysis"] = {k: deep.get(k) for k in (
                "status", "verify_status", "plan", "sandbox", "debug_status",
                "debug_branches", "limitations", "rationale", "expected_outputs")}
            slim["deep_analysis"]["code"] = str(deep.get("code") or "")[:8000]
            try:
                result_raw = json.dumps(deep.get("result"), ensure_ascii=False, default=str)
                if len(result_raw) <= 40000:
                    slim["deep_analysis"]["result"] = deep.get("result")
                else:
                    slim["deep_analysis"]["result"] = {
                        "summary": str((deep.get("result") or {}).get("summary") or "")[:2000],
                        "truncated": True,
                    }
            except Exception:
                slim["deep_analysis"]["result"] = None
        if "attachments" in meta:
            slim["attachments"] = WorkspaceStore._compact_attachments(meta.get("attachments"))
        steps = []
        for s in (meta.get("steps") or [])[:20]:
            if not isinstance(s, dict):
                continue
            step = {k: v for k, v in s.items() if k not in ("result_preview", "display")}
            step["result_preview"] = str(s.get("result_preview") or "")[:200]
            steps.append(step)
        slim["steps"] = steps
        slim["evidence"] = (meta.get("evidence") or [])[:20] if isinstance(meta.get("evidence"), list) else []
        slim["presentation"] = []
        remaining = MAX_META_BYTES - len(json.dumps(slim, ensure_ascii=False).encode("utf-8")) - 256
        for item in meta.get("presentation") or []:
            if not isinstance(item, dict):
                continue
            size = len(json.dumps(item, ensure_ascii=False).encode("utf-8")) + 1
            if size <= remaining:
                slim["presentation"].append(item)
                remaining -= size
        slim["meta_truncated"] = True
        raw = json.dumps(slim, ensure_ascii=False, separators=(",", ":"), default=str)
        if len(raw.encode("utf-8", "replace")) > MAX_META_BYTES:
            slim["presentation"] = []
            raw = json.dumps(slim, ensure_ascii=False, separators=(",", ":"), default=str)
        if len(raw.encode("utf-8", "replace")) > MAX_META_BYTES:
            fallback: Dict[str, Any] = {
                "stopped": str(meta.get("stopped"))[:32] if meta.get("stopped") is not None else None,
                "meta_truncated": True,
            }
            if "provider_kind" in meta:
                fallback["provider_kind"] = str(meta.get("provider_kind") or "")[:32]
            if "attachments" in meta:
                fallback["attachments"] = WorkspaceStore._compact_attachments(meta.get("attachments"))
            raw = json.dumps(fallback, ensure_ascii=False, separators=(",", ":"), default=str)
        return raw

    def append_message(self, owner: str, conversation_id: str, role: str,
                       content: str, meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        key = _owner_key(owner)
        cid = str(conversation_id)
        if role not in ("user", "assistant", "system"):
            raise WorkspaceError("invalid message role")
        content = str(content or "")
        if len(content) > MAX_MESSAGE_CHARS:
            content = content[:MAX_MESSAGE_CHARS]
        meta_json = self._trim_meta(meta)
        now = _now()
        with self._lock, self._connect() as conn:
            conv = conn.execute(
                "SELECT title, project_id FROM agent_conversations WHERE id=? AND owner_key=? AND archived=0",
                (cid, key)).fetchone()
            if conv is None:
                raise WorkspaceError("conversation not found", 404, "not_found")
            count = conn.execute(
                "SELECT COUNT(*) FROM agent_messages WHERE conversation_id=? AND owner_key=?",
                (cid, key)).fetchone()[0]
            cur = conn.execute(
                "INSERT INTO agent_messages(conversation_id,owner_key,role,content,meta_json,created_at) "
                "VALUES(?,?,?,?,?,?)", (cid, key, role, content, meta_json, now))
            msg_id = int(cur.lastrowid)
            new_title = conv["title"]
            if role == "user" and int(count or 0) == 0 and new_title in ("New conversation", "新对话", ""):
                new_title = derive_title(content)
            conn.execute(
                "UPDATE agent_conversations SET updated_at=?, title=? WHERE id=? AND owner_key=?",
                (now, new_title, cid, key))
            conn.execute(
                "UPDATE agent_projects SET updated_at=? WHERE id=? AND owner_key=?",
                (now, conv["project_id"], key))
        return {"id": msg_id, "conversation_id": cid, "role": role, "content": content,
                "meta": json.loads(meta_json or "{}"), "created_at": now}

    def _history_rows(self, conn: sqlite3.Connection, key: str, rows) -> List[Dict[str, Any]]:
        """Format stored messages for the LLM, including prior attachments."""
        out: List[Dict[str, Any]] = []
        for r in rows:
            content = str(r["content"] or "")
            if r["role"] == "user" and format_attachment_context is not None:
                try:
                    meta = json.loads(r["meta_json"] or "{}")
                except ValueError:
                    meta = {}
                atts = meta.get("attachments") if isinstance(meta, dict) else None
                if isinstance(atts, list) and atts:
                    ids = [str(a.get("id")) for a in atts
                           if isinstance(a, dict) and a.get("id")]
                    files = []
                    if ids:
                        placeholders = ",".join("?" for _ in ids)
                        try:
                            found = conn.execute(
                                "SELECT * FROM agent_uploads WHERE owner_key=? AND id IN (%s)" % placeholders,
                                tuple([key] + ids)).fetchall()
                            by_id = {str(x["id"]): dict(x) for x in found}
                            files = [by_id[i] for i in ids if i in by_id]
                        except sqlite3.Error:
                            files = []
                    ctx = format_attachment_context(
                        files, per_file_chars=2000, total_chars=MAX_HISTORY_ATTACHMENT_CHARS)
                    if ctx:
                        content = (content + ctx).strip()
            if content.strip():
                entry: Dict[str, Any] = {"role": r["role"], "content": content}
                try:
                    entry["id"] = int(r["id"])
                except (KeyError, IndexError, TypeError, ValueError):
                    pass
                out.append(entry)
        return out

    def history_for_llm(self, owner: str, conversation_id: str, limit: int = 12) -> List[Dict[str, str]]:
        key = _owner_key(owner)
        cid = str(conversation_id)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, role, content, meta_json FROM agent_messages WHERE conversation_id=? AND owner_key=? "
                "AND role IN ('user','assistant') ORDER BY id DESC LIMIT ?",
                (cid, key, max(1, int(limit)))).fetchall()
            rows = list(reversed(rows))
            out = self._history_rows(conn, key, rows)
        return [{"role": i["role"], "content": i["content"]} for i in out]

    def context_for_llm(self, owner: str, conversation_id: str) -> Dict[str, Any]:
        """Return the incremental LLM context for a conversation.

        ``summary`` holds older turns already compressed in earlier requests,
        ``upto`` is the highest message id folded into it and ``items`` are the
        messages after that watermark (with ids) that are still sent verbatim
        until they age out of the context budget.
        """
        key = _owner_key(owner)
        cid = str(conversation_id)
        with self._connect() as conn:
            conv = conn.execute(
                "SELECT context_summary, context_summary_upto FROM agent_conversations "
                "WHERE id=? AND owner_key=? AND archived=0", (cid, key)).fetchone()
            if conv is None:
                raise WorkspaceError("conversation not found", 404, "not_found")
            summary = str(conv["context_summary"] or "")
            upto = int(conv["context_summary_upto"] or 0)
            rows = conn.execute(
                "SELECT id, role, content, meta_json FROM agent_messages WHERE conversation_id=? AND owner_key=? "
                "AND role IN ('user','assistant') AND id>? ORDER BY id ASC",
                (cid, key, upto)).fetchall()
            items = self._history_rows(conn, key, rows)
        return {"items": items, "summary": summary, "upto": upto}

    def save_context_summary(self, owner: str, conversation_id: str, summary: str, upto: int) -> None:
        key = _owner_key(owner)
        cid = str(conversation_id)
        text = str(summary or "")[:16000]
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE agent_conversations SET context_summary=?, context_summary_upto=? "
                "WHERE id=? AND owner_key=?",
                (text, max(0, int(upto or 0)), cid, key))

    def stats(self, owner: str) -> Dict[str, int]:
        key = _owner_key(owner)
        with self._connect() as conn:
            projects = conn.execute(
                "SELECT COUNT(*) FROM agent_projects WHERE owner_key=? AND archived=0", (key,)).fetchone()[0]
            convs = conn.execute(
                "SELECT COUNT(*) FROM agent_conversations WHERE owner_key=? AND archived=0", (key,)).fetchone()[0]
            msgs = conn.execute(
                "SELECT COUNT(*) FROM agent_messages WHERE owner_key=?", (key,)).fetchone()[0]
        return {"projects": int(projects or 0), "conversations": int(convs or 0), "messages": int(msgs or 0)}

    # ----------------------------------------------------- turn inbox & lock
    def claim_turn(self, owner: str, request_id: str, conversation_id: str = "", *,
                   kind: str = "chat", lease_seconds: Optional[float] = None,
                   wait_seconds: Optional[float] = None) -> Dict[str, Any]:
        """Claim one chat turn idempotently and serialize per conversation.

        Returns ``{"status": "acquired"|"replay"|"busy"|"in_progress", ...}``.
        The same ``(owner, request_id)`` is executed once; duplicates either
        wait for the active turn and replay its response, or return the cached
        response immediately once done.  Different requests on the same
        conversation wait for the conversation lock (FIFO not guaranteed, one
        active turn at a time); other conversations proceed in parallel.
        """
        key = _owner_key(owner)
        req = str(request_id or "").strip()
        if not req or len(req) > 80:
            raise WorkspaceError("request_id must be 1-80 chars", 400, "invalid_request_id")
        conv = str(conversation_id or "")
        try:
            lease = float(lease_seconds if lease_seconds is not None
                          else os.environ.get("PVDB_AGENT_TURN_LEASE_S", "600"))
        except (TypeError, ValueError):
            lease = 600.0
        lease = max(1.0, min(3600.0, lease))
        try:
            wait = float(wait_seconds if wait_seconds is not None
                         else os.environ.get("PVDB_AGENT_TURN_LOCK_WAIT_S", "30"))
        except (TypeError, ValueError):
            wait = 30.0
        wait = max(0.0, min(300.0, wait))
        deadline = time.time() + wait
        inbox_id = "turn_" + uuid.uuid4().hex[:20]
        now = time.time()
        while True:
            now = time.time()
            existing = None
            with self._lock:
                conn = self._connect()
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    # Drop expired locks and expired active inbox rows so a
                    # crashed worker cannot block the conversation forever.
                    if conv:
                        conn.execute(
                            "DELETE FROM agent_conversation_locks WHERE owner_key=? "
                            "AND conversation_id=? AND lease_until < ?",
                            (key, conv, now))
                    existing = conn.execute(
                        "SELECT * FROM agent_turn_inbox WHERE owner_key=? AND request_id=?",
                        (key, req)).fetchone()
                    if existing is not None and str(existing["status"] or "") == "done":
                        try:
                            cached = json.loads(existing["result_json"] or "{}")
                        except (TypeError, ValueError):
                            cached = {}
                        conn.commit()
                        return {"status": "replay", "inbox_id": existing["id"],
                                "request_id": req, "result": cached}
                    active_same = (existing is not None
                                   and str(existing["status"] or "") in ("queued", "running")
                                   and float(existing["lease_until"] or 0) > now)
                    lock_row = None
                    if conv:
                        lock_row = conn.execute(
                            "SELECT * FROM agent_conversation_locks WHERE owner_key=? "
                            "AND conversation_id=?", (key, conv)).fetchone()
                    lock_held = bool(lock_row is not None
                                     and str(lock_row["request_id"] or "") != req
                                     and float(lock_row["lease_until"] or 0) > now)
                    if not active_same and not lock_held:
                        if conv:
                            conn.execute(
                                "INSERT OR REPLACE INTO agent_conversation_locks"
                                "(owner_key, conversation_id, request_id, lease_until, updated_at) "
                                "VALUES(?,?,?,?,?)", (key, conv, req, now + lease, now))
                        if existing is None:
                            conn.execute(
                                "INSERT INTO agent_turn_inbox"
                                "(id, owner_key, conversation_id, request_id, kind, status, "
                                "lease_until, result_json, error, created_at, updated_at) "
                                "VALUES(?,?,?,?,?, 'running', ?, '', '', ?, ?)",
                                (inbox_id, key, conv, req, str(kind or "chat")[:32],
                                 now + lease, now, now))
                            row_id = inbox_id
                        else:
                            row_id = str(existing["id"])
                            conn.execute(
                                "UPDATE agent_turn_inbox SET status='running', conversation_id=?, "
                                "kind=?, lease_until=?, result_json='', error='', updated_at=? "
                                "WHERE id=?", (conv, str(kind or "chat")[:32], now + lease,
                                               now, row_id))
                        conn.commit()
                        return {"status": "acquired", "inbox_id": row_id,
                                "request_id": req, "lease_until": now + lease,
                                "lease_seconds": lease}
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise
                finally:
                    conn.close()
            if now >= deadline:
                if existing is not None and str(existing["status"] or "") in ("queued", "running"):
                    return {"status": "in_progress", "inbox_id": str(existing["id"]),
                            "request_id": req}
                return {"status": "busy", "request_id": req}
            time.sleep(0.05)

    def turn_status(self, owner: str, request_id: str) -> Optional[Dict[str, Any]]:
        key = _owner_key(owner)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_turn_inbox WHERE owner_key=? AND request_id=?",
                (key, str(request_id or "").strip())).fetchone()
        if row is None:
            return None
        return {"id": row["id"], "request_id": row["request_id"],
                "conversation_id": row["conversation_id"], "kind": row["kind"],
                "status": row["status"], "lease_until": float(row["lease_until"] or 0),
                "error": row["error"] or "", "created_at": float(row["created_at"] or 0),
                "updated_at": float(row["updated_at"] or 0)}

    def renew_turn(self, owner: str, request_id: str, lease_seconds: Optional[float] = None,
                   now: Optional[float] = None) -> bool:
        """Extend an active turn's inbox/lock lease without stealing ownership.

        Returns False once the lease has expired, the turn is no longer
        running, or another request owns the conversation lock.  A heartbeat
        thread uses this so long running tool calls cannot let the lock lapse
        and allow a second tab to start a concurrent turn on the same thread.
        """
        key = _owner_key(owner)
        req = str(request_id or "").strip()
        if not req:
            return False
        try:
            lease = float(lease_seconds if lease_seconds is not None
                          else os.environ.get("PVDB_AGENT_TURN_LEASE_S", "600"))
        except (TypeError, ValueError):
            lease = 600.0
        lease = max(1.0, min(3600.0, lease))
        ts = float(now) if now is not None else time.time()
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT conversation_id, status, lease_until FROM agent_turn_inbox "
                "WHERE owner_key=? AND request_id=?", (key, req)).fetchone()
            if (row is None or str(row["status"] or "") != "running"
                    or float(row["lease_until"] or 0) <= ts):
                conn.rollback()
                return False
            conv = str(row["conversation_id"] or "")
            if conv:
                lock = conn.execute(
                    "SELECT request_id, lease_until FROM agent_conversation_locks "
                    "WHERE owner_key=? AND conversation_id=?", (key, conv)).fetchone()
                if (lock is None or str(lock["request_id"] or "") != req
                        or float(lock["lease_until"] or 0) <= ts):
                    conn.rollback()
                    return False
            until = ts + lease
            conn.execute(
                "UPDATE agent_turn_inbox SET lease_until=?, updated_at=? "
                "WHERE owner_key=? AND request_id=?", (until, ts, key, req))
            if conv:
                conn.execute(
                    "UPDATE agent_conversation_locks SET lease_until=?, updated_at=? "
                    "WHERE owner_key=? AND conversation_id=? AND request_id=?",
                    (until, ts, key, conv, req))
            conn.commit()
        return True

    def complete_turn(self, owner: str, request_id: str,
                      payload: Dict[str, Any]) -> bool:
        key = _owner_key(owner)
        req = str(request_id or "").strip()
        now = time.time()
        try:
            raw = json.dumps(payload if isinstance(payload, dict) else {},
                             ensure_ascii=False, separators=(",", ":"), default=str)
        except (TypeError, ValueError):
            raw = json.dumps({"ok": True, "request_id": req})
        if len(raw) > 4_000_000:
            slim = {
                "ok": True, "replayed": True, "request_id": req,
                "answer": str((payload or {}).get("answer") or "")[:200000],
                "stopped": (payload or {}).get("stopped"),
                "answer_status": (payload or {}).get("answer_status"),
                "note": "Full response exceeded inbox replay storage; resend with a new request_id for full detail.",
            }
            raw = json.dumps(slim, ensure_ascii=False, separators=(",", ":"))
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT conversation_id FROM agent_turn_inbox WHERE owner_key=? AND request_id=?",
                (key, req)).fetchone()
            if row is None:
                conn.rollback()
                return False
            conn.execute(
                "UPDATE agent_turn_inbox SET status='done', result_json=?, lease_until=0, "
                "error='', updated_at=? WHERE owner_key=? AND request_id=?",
                (raw, now, key, req))
            conv = str(row["conversation_id"] or "")
            if conv:
                conn.execute(
                    "DELETE FROM agent_conversation_locks WHERE owner_key=? "
                    "AND conversation_id=? AND request_id=?", (key, conv, req))
            conn.commit()
        return True

    def fail_turn(self, owner: str, request_id: str, error: str = "") -> bool:
        key = _owner_key(owner)
        req = str(request_id or "").strip()
        now = time.time()
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT conversation_id FROM agent_turn_inbox WHERE owner_key=? AND request_id=?",
                (key, req)).fetchone()
            if row is None:
                conn.rollback()
                return False
            conn.execute(
                "UPDATE agent_turn_inbox SET status='failed', lease_until=0, error=?, "
                "updated_at=? WHERE owner_key=? AND request_id=?",
                (str(error or "")[:400], now, key, req))
            conv = str(row["conversation_id"] or "")
            if conv:
                conn.execute(
                    "DELETE FROM agent_conversation_locks WHERE owner_key=? "
                    "AND conversation_id=? AND request_id=?", (key, conv, req))
            conn.commit()
        return True

    def project_conversation_messages(self, owner: str, conversation_id: str,
                                      after_seq: int = 0) -> List[Dict[str, Any]]:
        """Project the persisted append-only event log into model messages."""
        try:
            from agent_runtime.session_events import project_messages
        except Exception:
            return []
        events = self.list_session_events(owner, conversation_id,
                                          after_seq=after_seq, limit=5000)
        return project_messages(events)

    # ---------------------------------------------------------------- cleanup
    def cleanup(self, *, days: float = DEFAULT_HISTORY_DAYS, now: Optional[float] = None,
                dry_run: bool = False) -> Dict[str, int]:
        cutoff = float(now if now is not None else _now()) - float(days) * 86400.0
        result = {"deleted_projects": 0, "deleted_conversations": 0, "deleted_messages": 0,
                  "deleted_uploads": 0}
        with self._lock, self._connect() as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "agent_conversations" not in tables:
                return result
            old_convs = [r[0] for r in conn.execute(
                "SELECT id FROM agent_conversations WHERE updated_at < ?", (cutoff,)).fetchall()]
            for cid in old_convs:
                cnt = conn.execute("SELECT COUNT(*) FROM agent_messages WHERE conversation_id=?", (cid,)).fetchone()[0]
                if dry_run:
                    result["deleted_conversations"] += 1
                    result["deleted_messages"] += int(cnt or 0)
                else:
                    # Re-check activity in the DELETE itself so a turn refreshed after
                    # the candidate query cannot lose its history to the sweeper.
                    cur = conn.execute(
                        "DELETE FROM agent_conversations WHERE id=? AND updated_at < ?",
                        (cid, cutoff))
                    if not cur.rowcount:
                        continue
                    msgs = conn.execute("DELETE FROM agent_messages WHERE conversation_id=?", (cid,))
                    result["deleted_messages"] += max(0, msgs.rowcount)
                    result["deleted_conversations"] += 1
            if "agent_messages" in tables:
                orphan_where = ("created_at < ? AND conversation_id NOT IN "
                                "(SELECT id FROM agent_conversations)")
                if dry_run:
                    result["deleted_messages"] += int(conn.execute(
                        "SELECT COUNT(*) FROM agent_messages WHERE " + orphan_where, (cutoff,)).fetchone()[0] or 0)
                else:
                    cur = conn.execute("DELETE FROM agent_messages WHERE " + orphan_where, (cutoff,))
                    result["deleted_messages"] += max(0, cur.rowcount)
            if "agent_projects" in tables:
                old_projects = [r[0] for r in conn.execute(
                    "SELECT p.id FROM agent_projects p WHERE p.updated_at < ? AND NOT EXISTS "
                    "(SELECT 1 FROM agent_conversations c WHERE c.project_id=p.id AND c.owner_key=p.owner_key)",
                    (cutoff,)).fetchall()]
                for pid in old_projects:
                    if dry_run:
                        result["deleted_projects"] += 1
                        continue
                    cur = conn.execute(
                        "DELETE FROM agent_projects WHERE id=? AND updated_at < ? AND NOT EXISTS "
                        "(SELECT 1 FROM agent_conversations c WHERE c.project_id=agent_projects.id "
                        "AND c.owner_key=agent_projects.owner_key)",
                        (pid, cutoff))
                    if cur.rowcount:
                        result["deleted_projects"] += 1
            if "agent_uploads" in tables:
                if dry_run:
                    result["deleted_uploads"] = int(conn.execute(
                        "SELECT COUNT(*) FROM agent_uploads WHERE created_at < ?", (cutoff,)).fetchone()[0] or 0)
                else:
                    cur = conn.execute("DELETE FROM agent_uploads WHERE created_at < ?", (cutoff,))
                    result["deleted_uploads"] = max(0, cur.rowcount)
            if not dry_run and "artifact_reviews" in tables and "agent_artifacts" in tables:
                # Artifacts may be physically removed by project cascades or
                # soft-deleted in other routes; avoid leaving review rows
                # pointing at absent/deleted artifacts after retention sweeps.
                conn.execute(
                    "DELETE FROM artifact_reviews WHERE file_id NOT IN "
                    "(SELECT id FROM agent_artifacts) OR file_id IN "
                    "(SELECT id FROM agent_artifacts WHERE deleted=1)")
            if not dry_run:
                conn.commit()
            else:
                conn.rollback()
        return result


# ---------------------------------------------------------------------------
# Flask routes
# ---------------------------------------------------------------------------

def _load_env_config() -> Dict[str, str]:
    cfg: Dict[str, str] = {}
    for p in (Path("/opt/plant_virus_db/.env"), _MODULE_DIR / ".env"):
        try:
            if not p.exists():
                continue
            with open(p, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        cfg[k.strip()] = v.strip().strip('"').strip("'")
        except OSError:
            continue
    return cfg


def _default_state_dir() -> Path:
    if Path("/var/lib/pvdb-agent").is_dir():
        return Path("/var/lib/pvdb-agent")
    return _MODULE_DIR.parent.parent.parent / "src/web/api_gateway" / "agent_runtime"


def _workspace_db_from_config(cfg: Dict[str, str]) -> Path:
    env_db = (cfg.get("PVDB_AGENT_WORKSPACE_DB") or os.environ.get("PVDB_AGENT_WORKSPACE_DB") or "").strip()
    if env_db:
        return Path(env_db)
    tasks_db = (cfg.get("PVDB_AGENT_TASKS_DB") or os.environ.get("PVDB_AGENT_TASKS_DB") or "").strip()
    if tasks_db:
        return Path(tasks_db).parent / "agent_workspace.db"
    return _default_state_dir() / "agent_workspace.db"


def register_agent_workspace_routes(app, *, config: Optional[Dict[str, str]] = None,
                                    store: Optional[WorkspaceStore] = None,
                                    tool_names_provider: Optional[Callable[[], List[str]]] = None,
                                    solution_store: Any = None) -> WorkspaceStore:
    cfg = dict(config) if config is not None else _load_env_config()
    if store is None:
        store = WorkspaceStore(_workspace_db_from_config(cfg))
    try:
        retention_days = float(
            (cfg.get("PVDB_AGENT_HISTORY_DAYS") or os.environ.get("PVDB_AGENT_HISTORY_DAYS") or DEFAULT_HISTORY_DAYS))
    except (TypeError, ValueError):
        retention_days = DEFAULT_HISTORY_DAYS

    from agent_identity import browser_scope, install_privacy, private_identity
    install_privacy(app)

    def _identity():
        return private_identity(_pvdb_sso)

    def _attach_guest(resp, new_guest):
        if new_guest and _pvdb_sso is not None:
            try:
                _pvdb_sso.set_guest_cookie(resp, new_guest)
            except Exception:
                pass
        return resp

    def _err(message: str, status: int = 400, code: str = "invalid_request"):
        return jsonify({"ok": False, "error": message, "code": code}), status

    def _owner_ok():
        owner, user, new_guest = _identity()
        return owner, user, new_guest

    _tool_names_cache: List[Optional[List[str]]] = [None]

    def _tool_names():
        if _tool_names_cache[0] is None:
            names = []
            if tool_names_provider is not None:
                try:
                    names = [str(n) for n in (tool_names_provider() or [])]
                except Exception:
                    names = []
            _tool_names_cache[0] = names
        return _tool_names_cache[0] or []

    def _normalize_tools(value):
        if value is None:
            return None
        if isinstance(value, str):
            value = [v.strip() for v in value.split(",") if v.strip()]
        if not isinstance(value, list):
            raise WorkspaceError("allowed_tools must be a list, comma string, or null")
        known = set(_tool_names())
        out = []
        for raw in value:
            name = str(raw or "").strip().lower()
            if not TOOL_NAME_RE.match(name):
                raise WorkspaceError("invalid tool name in allowed_tools: %r" % name)
            if known and name not in known:
                raise WorkspaceError("unknown tool in allowed_tools: %s" % name, 400, "unknown_tools")
            if name not in out:
                out.append(name)
        if len(out) > 64:
            raise WorkspaceError("too many allowed tools (max 64)")
        return out

    def _normalize_skills(value):
        if value is None:
            return []
        if isinstance(value, str):
            value = [v.strip() for v in value.split(",") if v.strip()]
        if not isinstance(value, list):
            raise WorkspaceError("default_skills must be a list")
        out = []
        for raw in value:
            name = str(raw or "").strip().lower()
            if not SKILL_NAME_RE.match(name):
                raise WorkspaceError("invalid skill name: %r" % name)
            if name not in out:
                out.append(name)
        if len(out) > 8:
            raise WorkspaceError("too many default skills (max 8)")
        return out

    def _normalize_examples(value):
        if value is None:
            return []
        if not isinstance(value, list):
            raise WorkspaceError("example_questions must be a list")
        out = []
        for raw in value:
            text = str(raw or "").strip()
            if not text:
                continue
            out.append(text[:MAX_EXAMPLE_QUESTION_CHARS])
        if len(out) > MAX_EXAMPLE_QUESTIONS:
            raise WorkspaceError("too many example questions (max %d)" % MAX_EXAMPLE_QUESTIONS)
        return out

    def _recipe_payload(key):
        recipe = get_recipe(key)
        if recipe is None:
            raise WorkspaceError("unknown recipe: %s" % key, 404, "unknown_recipe")
        return dict(recipe)

    def _call(fn, owner, new_guest):
        try:
            data = fn()
            resp = jsonify({"ok": True, **(data if isinstance(data, dict) else {"data": data})})
            return _attach_guest(resp, new_guest)
        except WorkspaceError as exc:
            resp, status = _err(exc.message, exc.status, exc.code)
            return _attach_guest(resp, new_guest), status
        except Exception as exc:  # noqa: BLE001
            app.logger.warning("agent workspace error: %s", type(exc).__name__)
            resp, status = _err("workspace error", 500, "workspace_error")
            return _attach_guest(resp, new_guest), status

    @app.route("/api/agent/workspace/session", methods=["GET"])
    def pvdp_workspace_session():
        owner, _user, new_guest = _owner_ok()
        return _attach_guest(jsonify(ok=True, workspace_scope=browser_scope(owner)), new_guest)

    def workspace_meta():
        owner, user, new_guest = _owner_ok()
        stats = store.stats(owner)
        try:
            from agent_models import list_models, default_model
            models = list_models(cfg)
            default_model_id = default_model(cfg)
        except Exception:
            models = []
            default_model_id = "deepseek-flash"
        server_providers = [{
            "id": "server", "name": "PVDB Server",
            "description": "Server-managed API configured on the platform.",
            "custom": False, "models": models,
        }]
        try:
            from agent_ofm import ofm_provider
            free_provider = ofm_provider(cfg)
            if free_provider:
                server_providers.append(free_provider)
        except Exception:
            pass
        try:
            from agent_opencode import opencode_provider
            opencode = opencode_provider(cfg)
            if opencode:
                server_providers.append(opencode)
        except Exception:
            pass
        try:
            from agent_uploads import (
                MAX_UPLOAD_BYTES, MAX_UPLOAD_FILES, MAX_UPLOAD_STORED_CHARS,
                MAX_ATTACHMENT_PROMPT_CHARS, MAX_ATTACHMENT_TOTAL_CHARS, allowed_extensions,
            )
            upload_limits = {
                "max_bytes": MAX_UPLOAD_BYTES,
                "max_files": MAX_UPLOAD_FILES,
                "max_stored_chars": MAX_UPLOAD_STORED_CHARS,
                "max_prompt_chars_per_file": MAX_ATTACHMENT_PROMPT_CHARS,
                "max_prompt_chars_total": MAX_ATTACHMENT_TOTAL_CHARS,
                "extensions": allowed_extensions(),
            }
        except Exception:
            upload_limits = {"max_bytes": 5 * 1024 * 1024, "max_files": 5, "extensions": []}
        try:
            context_budget_chars = max(800, min(2_000_000, int(
                cfg.get("PVDB_AGENT_CONTEXT_CHARS") or os.environ.get("PVDB_AGENT_CONTEXT_CHARS") or 1_000_000)))
        except (TypeError, ValueError):
            context_budget_chars = 1_000_000
        resp = jsonify({
            "ok": True,
            "service": "pvdb-agent-workspace",
            "authenticated": bool(user),
            "owner_kind": "account" if user else "guest",
            "display_name": (user or {}).get("email") or ("Guest" if not user else "Account"),
            "email": (user or {}).get("email") or "",
            "login_url": "/account/login?next=/agent/",
            "account_url": "/account/",
            "register_url": "/account/register",
            "mcp_endpoint": "/mcp",
            "mcp_help_url": "/help/mcp.html",
            "skills_api": "/api/agent/skills",
            "workspace_scope": browser_scope(owner),
            "history_retention_days": retention_days,
            "retention_basis": {"conversation": "updated_at", "upload": "created_at"},
            "max_steps": 16,
            "context_budget_chars": context_budget_chars,
            "limits": {
                "projects": MAX_PROJECTS,
                "conversations_per_project": MAX_CONVERSATIONS_PER_PROJECT,
            },
            "stats": stats,
            "recipes": list_recipes(),
            "tool_names": _tool_names(),
            "models": models,
            "default_model": default_model_id,
            "server_providers": server_providers,
            "upload": upload_limits,
            "features": [
                "projects", "conversations", "server_history", "skills", "mcp_tools",
                "analysis_tools", "local_browser_tools", "streaming", "confirmation",
                "model_switching", "file_uploads", "free_provider",
            ],
        })
        return _attach_guest(resp, new_guest)

    def projects_collection():
        owner, _user, new_guest = _owner_ok()
        if request.method == "GET":
            return _call(lambda: {"projects": store.list_projects(owner)}, owner, new_guest)
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return _attach_guest(_err("JSON body required")[0], new_guest), 400
        def _create():
            recipe = _recipe_payload(body.get("recipe") or body.get("recipe_key") or "general")
            return {"project": store.create_project(
                owner,
                body.get("title") or recipe.get("title") or "New project",
                body.get("description") if "description" in body else recipe.get("description", ""),
                recipe_key=recipe.get("key") or "general",
                system_prompt=body.get("system_prompt") if "system_prompt" in body else recipe.get("system_prompt", ""),
                allowed_tools=_normalize_tools(body.get("allowed_tools") if "allowed_tools" in body else recipe.get("allowed_tools")),
                default_skills=_normalize_skills(body.get("default_skills") if "default_skills" in body else recipe.get("default_skills")),
                example_questions=_normalize_examples(body.get("example_questions") if "example_questions" in body else recipe.get("example_questions")),
            )}
        return _call(_create, owner, new_guest)

    _audit_cache_lock = threading.Lock()
    _audit_cache: "OrderedDict[tuple, tuple]" = OrderedDict()
    AUDIT_CACHE_TTL = 60.0
    AUDIT_CACHE_MAX = 64

    def _audit_cache_get(key):
        now = time.time()
        with _audit_cache_lock:
            hit = _audit_cache.get(key)
            if hit is None:
                return None
            if now - hit[0] >= AUDIT_CACHE_TTL:
                _audit_cache.pop(key, None)
                return None
            _audit_cache.move_to_end(key)
            return hit[1]

    def _audit_cache_put(key, payload):
        with _audit_cache_lock:
            _audit_cache[key] = (time.time(), payload)
            _audit_cache.move_to_end(key)
            while len(_audit_cache) > AUDIT_CACHE_MAX:
                _audit_cache.popitem(last=False)

    def dataset_audit(dataset):
        import urllib.request
        from agent_runtime.pvdp_reference import full_counts, structured_counts
        _owner, _user, new_guest = _owner_ok()

        def audit_err(message, status=400, code='invalid_request'):
            resp, status = _err(message, status, code)
            return _attach_guest(resp, new_guest), status

        def audit_ok(payload):
            resp = jsonify(payload)
            resp.headers['Cache-Control'] = 'no-store'
            return _attach_guest(resp, new_guest)

        spec = None
        cache_key = None
        if request.method == 'POST':
            if (not request.is_json or request.content_length is None
                    or request.content_length > 8192):
                return audit_err('Small JSON recipe required', 400)
            spec = request.get_json(silent=True)
            if not isinstance(spec, dict) or spec.get('dataset') != dataset:
                return audit_err('Invalid dataset', 400)
            try:
                encoded = json.dumps(spec, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
            except (TypeError, ValueError):
                encoded = repr(spec)
            cache_key = ('POST', dataset, encoded)
            cached = _audit_cache_get(cache_key)
            if cached is not None:
                return audit_ok(cached)
        else:
            cached = _audit_cache_get(('GET', dataset))
            if cached is not None:
                return audit_ok(cached)
        try:
            import http.client
            import urllib.error
            class _NoRedirect(urllib.request.HTTPRedirectHandler):
                def redirect_request(self, req, fp, code, msg, headers, newurl):
                    raise urllib.error.HTTPError(
                        req.full_url, code, 'redirects are not followed', headers, fp)
            opener = urllib.request.build_opener(
                urllib.request.ProxyHandler({}), _NoRedirect())
            with opener.open('http://127.0.0.1:5010/api/v1/', timeout=4) as response:
                catalog = json.load(response)
        except (ValueError, OSError, http.client.HTTPException):
            return audit_err('Catalog unavailable', 503, 'unavailable')
        if request.method == 'POST':
            try:
                analysis = structured_counts(catalog, spec)
            except (TypeError, ValueError) as exc:
                return audit_err(str(exc), 400, 'invalid_arguments')
            except FileNotFoundError:
                return audit_err('No complete table available', 404, 'not_found')
            except OSError:
                return audit_err('Dataset cache unavailable', 503, 'unavailable')
            except sqlite3.Error:
                return audit_err('Table unavailable or query timeout', 503, 'unavailable')
            payload = {'ok': True, 'analysis': analysis}
            _audit_cache_put(cache_key, payload)
            return audit_ok(payload)
        try:
            for group in catalog['modules'].values():
                for item in group['datasets']:
                    if item['endpoint'].split('/api/v1/')[-1].replace('/', '.') == dataset:
                        result = full_counts(item, raise_errors=True)
                        if result:
                            payload = {'ok': True, 'counts': result}
                            _audit_cache_put(('GET', dataset), payload)
                            return audit_ok(payload)
                        return audit_err('No complete table available', 404, 'not_found')
        except (KeyError, TypeError, AttributeError):
            return audit_err('Catalog unavailable', 503, 'unavailable')
        except FileNotFoundError:
            return audit_err('No complete table available', 404, 'not_found')
        except OSError:
            return audit_err('Dataset cache unavailable', 503, 'unavailable')
        except sqlite3.Error:
            return audit_err('Table unavailable or query timeout', 503, 'unavailable')
        return audit_err('Unknown dataset', 404, 'not_found')

    app.add_url_rule('/api/agent/counts/<dataset>','pvdp_counts',dataset_audit,methods=['GET','POST'])

    def project_artifacts(project_id, file_id=None):
        import base64
        import binascii
        owner, user, new_guest = _owner_ok()
        if not user:
            resp, status = _err('Sign in to sync project files', 401)
            return _attach_guest(resp, new_guest), status
        key = _owner_key(owner)
        def execute():
            if request.method != 'GET' and not request.is_json:
                raise WorkspaceError('JSON required', 415)
            if request.headers.get('Sec-Fetch-Site') == 'cross-site':
                raise WorkspaceError('Cross-site request', 403)
            if (request.content_length or 0) > 3000000:
                raise WorkspaceError('File too large', 413)
            with store._connect() as conn:
                conn.execute('BEGIN IMMEDIATE')
                if not conn.execute('SELECT 1 FROM agent_projects WHERE owner_key=? AND id=? AND archived=0',
                                    (key,project_id)).fetchone():
                    raise WorkspaceError('Project not found',404)
                conn.execute('''CREATE TABLE IF NOT EXISTS agent_artifacts(
                    id TEXT PRIMARY KEY, owner_key TEXT NOT NULL, project_id TEXT NOT NULL,
                    name TEXT NOT NULL, version INTEGER NOT NULL, source TEXT, conversation TEXT,
                    created TEXT NOT NULL, ext TEXT NOT NULL, payload BLOB NOT NULL, deleted INTEGER DEFAULT 0,
                    UNIQUE(owner_key,project_id,name,version))''')
                conn.execute('''CREATE TRIGGER IF NOT EXISTS agent_artifact_cleanup AFTER DELETE ON agent_projects
                    BEGIN DELETE FROM agent_artifacts WHERE owner_key=OLD.owner_key AND project_id=OLD.id; END''')
                artifact_cols = {r[1] for r in conn.execute('PRAGMA table_info(agent_artifacts)')}
                if 'folder' not in artifact_cols:
                    conn.execute("ALTER TABLE agent_artifacts ADD COLUMN folder TEXT NOT NULL DEFAULT ''")
                if 'snapshot' not in artifact_cols:
                    conn.execute("ALTER TABLE agent_artifacts ADD COLUMN snapshot TEXT NOT NULL DEFAULT ''")
                data = (key,project_id)
                if request.method=='PATCH':
                    body = request.get_json(silent=True)
                    if not isinstance(body,dict):
                        raise WorkspaceError('Expected object')
                    ids = body.get('ids')
                    if not isinstance(ids,list) or not 1<=len(ids)<=200 or not all(isinstance(v,str) for v in ids):
                        raise WorkspaceError('Select 1–200 files')
                    ids = list(dict.fromkeys(ids))
                    where = ' WHERE owner_key=? AND project_id=? AND deleted=0 AND id IN ('+','.join('?' for _ in ids)+')'
                    args = data+tuple(ids)
                    records = conn.execute('SELECT name,ext FROM agent_artifacts'+where,args).fetchall()
                    if len(records)!=len(ids):
                        raise WorkspaceError('Selection unavailable',404)
                    action=body.get('action')
                    if action=='move':
                        folder=str(body.get('folder') or '').strip()
                        if len(folder)>64 or any(ord(c)<32 for c in folder):
                            raise WorkspaceError('Invalid folder')
                        conn.execute('UPDATE agent_artifacts SET folder=?'+where,(folder,)+args)
                    elif action=='delete':
                        conn.execute("UPDATE agent_artifacts SET payload=X'',deleted=1,source='',conversation='',folder='',snapshot=''"+where,args)
                        conn.execute('CREATE TABLE IF NOT EXISTS artifact_reviews(file_id TEXT PRIMARY KEY, checked INTEGER, state TEXT, changes TEXT)')
                        conn.execute('DELETE FROM artifact_reviews WHERE file_id IN ('+','.join('?' for _ in ids)+')', tuple(ids))
                    elif action=='rename' and len(records)==1:
                        name=str(body.get('name') or '').strip()
                        if not 1<len(name)<=120 or not name.lower().endswith('.'+records[0]['ext']) or any(ord(c)<32 or c in '/'+chr(92) for c in name):
                            raise WorkspaceError('Invalid file name')
                        if conn.execute('SELECT 1 FROM agent_artifacts WHERE owner_key=? AND project_id=? AND name=?',data+(name,)).fetchone():
                            raise WorkspaceError('File name already used',409)
                        conn.execute('UPDATE agent_artifacts SET name=? WHERE owner_key=? AND project_id=? AND name=?',(name,)+data+(records[0]['name'],))
                    else:
                        raise WorkspaceError('Unsupported operation')
                    return {'changed':len(ids)}
                where = ' FROM agent_artifacts WHERE owner_key=? AND project_id=? AND deleted=0'
                if file_id:
                    where += ' AND id=?'
                    data += (file_id,)
                    if request.method == 'DELETE':
                        cursor = conn.execute("UPDATE agent_artifacts SET payload=X'',deleted=1,source='',conversation='',folder='',snapshot=''"+where[where.index(' WHERE'):], data)
                        if not cursor.rowcount:
                            raise WorkspaceError('File not found',404)
                        conn.execute('CREATE TABLE IF NOT EXISTS artifact_reviews(file_id TEXT PRIMARY KEY, checked INTEGER, state TEXT, changes TEXT)')
                        conn.execute('DELETE FROM artifact_reviews WHERE file_id=?', (file_id,))
                        return {'deleted':True}
                    row = conn.execute('SELECT payload'+where,data).fetchone()
                    if row is None:
                        raise WorkspaceError('File not found',404)
                    return {'content':base64.b64encode(row[0]).decode('ascii')}
                if request.method == 'GET':
                    usage=conn.execute('SELECT count(*),coalesce(sum(length(payload)),0) FROM agent_artifacts WHERE owner_key=? AND deleted=0',(key,)).fetchone()
                    conn.execute('CREATE TABLE IF NOT EXISTS artifact_reviews(file_id TEXT PRIMARY KEY, checked INTEGER, state TEXT, changes TEXT)')
                    files=[dict(r) for r in conn.execute(
                        'SELECT id,name,version,source,conversation,created,ext,folder,snapshot,length(payload) AS size,checked,state AS review_state,changes AS review_changes FROM agent_artifacts LEFT JOIN artifact_reviews ON file_id=id WHERE owner_key=? AND project_id=? AND deleted=0 ORDER BY created DESC',data)]
                    return {'usage':dict(files=usage[0],bytes=usage[1],max_files=200,max_bytes=52428800),'files':files}
                body = request.get_json(silent=True)
                if not isinstance(body,dict):
                    raise WorkspaceError('Expected object')
                name = str(body.get('name') or '').strip()
                ext = name.rsplit('.',1)[-1].lower()
                if not 1<len(name)<=120 or '.' not in name or ext not in ('md','tsv','png') or any(ord(c)<32 or c in '/'+chr(92) for c in name):
                    raise WorkspaceError('Invalid artifact name')
                try:
                    content = base64.b64decode(body.get('content',''),validate=True)
                    if ext!='png':
                        content.decode('utf8')
                    elif not content.startswith(bytes.fromhex('89504e470d0a1a0a0000000d49484452')):
                        raise WorkspaceError('Invalid PNG')
                except (ValueError,TypeError,binascii.Error):
                    raise WorkspaceError('Invalid content')
                if not content or len(content)>2097152:
                    raise WorkspaceError('Expected non-empty file up to 2 MiB',413)
                count,used = conn.execute('SELECT count(*),coalesce(sum(length(payload)),0) FROM agent_artifacts WHERE owner_key=? AND deleted=0',(key,)).fetchone()
                if count>=200 or used+len(content)>52428800:
                    raise WorkspaceError('Account storage limit reached',413)
                cid = str(body.get('conversation') or '')
                if cid and not conn.execute('SELECT 1 FROM agent_conversations WHERE owner_key=? AND project_id=? AND id=?',data+(cid,)).fetchone():
                    raise WorkspaceError('Unknown conversation',404)
                version = conn.execute('SELECT coalesce(max(version),0)+1 FROM agent_artifacts WHERE owner_key=? AND project_id=? AND name=?',data+(name,)).fetchone()[0]
                fid = uuid.uuid4().hex
                conn.execute('INSERT INTO agent_artifacts(id,owner_key,project_id,name,version,source,conversation,created,ext,payload) VALUES(?,?,?,?,?,?,?,?,?,?)',
                             (fid,key,project_id,name,version,str(body.get('source') or '')[:2000],cid,time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),ext,content))
                conn.execute('UPDATE agent_artifacts SET snapshot=? WHERE id=?',(str(body.get('snapshot') or '')[:2500],fid))
                return {'id':fid,'version':version}
        response = _call(execute,owner,new_guest)
        (response[0] if isinstance(response,tuple) else response).headers['Cache-Control']='private, no-store'
        return response

    app.add_url_rule('/api/agent/projects/<project_id>/artifacts','pvdp_artifacts',project_artifacts,methods=['GET','POST','PATCH'])
    app.add_url_rule('/api/agent/projects/<project_id>/artifacts/<file_id>','pvdp_artifact',project_artifacts,methods=['GET','DELETE'])

    def project_item(project_id: str):
        owner, _user, new_guest = _owner_ok()
        if request.method == "GET":
            return _call(lambda: {"project": store.get_project(owner, project_id),
                                  "conversations": store.list_conversations(owner, project_id)},
                         owner, new_guest)
        if request.method == "PATCH":
            body = request.get_json(silent=True) or {}
            if not isinstance(body, dict):
                return _attach_guest(_err("JSON body required")[0], new_guest), 400
            def _patch():
                patch = {}
                if "recipe" in body or "recipe_key" in body:
                    recipe = _recipe_payload(body.get("recipe") or body.get("recipe_key"))
                    patch.update({
                        "recipe_key": recipe.get("key") or "general",
                        "system_prompt": recipe.get("system_prompt", ""),
                        "allowed_tools": recipe.get("allowed_tools"),
                        "default_skills": recipe.get("default_skills") or [],
                        "example_questions": recipe.get("example_questions") or [],
                    })
                for key in ("title", "description", "archived"):
                    if key in body:
                        patch[key] = body[key]
                for key in ("system_prompt", "allowed_tools", "default_skills", "example_questions"):
                    if key in body:
                        patch[key] = body[key]
                if "allowed_tools" in patch:
                    patch["allowed_tools"] = _normalize_tools(patch["allowed_tools"])
                if "default_skills" in patch:
                    patch["default_skills"] = _normalize_skills(patch["default_skills"])
                if "example_questions" in patch:
                    patch["example_questions"] = _normalize_examples(patch["example_questions"])
                return {"project": store.update_project(owner, project_id, patch)}
            return _call(_patch, owner, new_guest)
        if request.method == "DELETE":
            def _delete_project():
                result = store.delete_project(owner, project_id)
                if solution_store is not None:
                    try:
                        result["deleted_solutions"] = int(solution_store.delete_by_project(owner, project_id))
                    except Exception:
                        app.logger.warning("solution memory cascade delete failed")
                return result
            return _call(_delete_project, owner, new_guest)
        return _attach_guest(_err("method not allowed", 405, "method_not_allowed")[0], new_guest), 405

    def conversations_collection():
        owner, _user, new_guest = _owner_ok()
        if request.method == "GET":
            project_id = str(request.args.get("project_id") or "").strip()
            if not project_id:
                return _attach_guest(_err("project_id is required")[0], new_guest), 400
            return _call(lambda: {"conversations": store.list_conversations(owner, project_id)},
                         owner, new_guest)
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return _attach_guest(_err("JSON body required")[0], new_guest), 400
        return _call(lambda: {"conversation": store.create_conversation(
            owner, body.get("project_id"), body.get("title"))}, owner, new_guest)

    def conversation_search():
        owner, _user, new_guest = _owner_ok()
        project_id = str(request.args.get("project_id") or "").strip()
        query = str(request.args.get("q") or "").strip()
        if not project_id:
            return _attach_guest(_err("project_id is required")[0], new_guest), 400
        if not query or len(query) > 100:
            return _attach_guest(_err("q must be 1-100 characters")[0], new_guest), 400
        return _call(lambda: {"results": store.search_messages(owner, project_id, query, 40)},
                     owner, new_guest)

    def conversation_export(conversation_id: str):
        owner, _user, new_guest = _owner_ok()
        try:
            detail = store.get_conversation_detail(owner, conversation_id)
        except WorkspaceError as exc:
            resp, status = _err(exc.message, exc.status, exc.code)
            return _attach_guest(resp, new_guest), status
        fmt = str(request.args.get("format") or "json").strip().lower()
        if fmt not in ("json", "markdown", "md"):
            resp, status = _err("format must be json or markdown", 400)
            return _attach_guest(resp, new_guest), status
        filename = "pvdb-agent-%s.%s" % (conversation_id, "md" if fmt != "json" else "json")
        if fmt == "json":
            payload = {"schema": "pvdb-agent-conversation/1", "exported_at": time.time(),
                       "conversation": detail}
            resp = Response(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                            mimetype="application/json")
        else:
            lines = ["# " + (detail.get("title") or "Conversation"), "",
                     "- Project: " + str(detail.get("project_title") or ""),
                     "- Conversation ID: " + str(detail.get("id") or ""),
                     "- Exported: " + time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), ""]
            for message in detail.get("messages") or []:
                role = str(message.get("role") or "assistant").title()
                lines.append("## " + role)
                lines.append("")
                lines.append(str(message.get("content") or ""))
                meta = message.get("meta") if isinstance(message.get("meta"), dict) else {}
                steps = meta.get("steps") if isinstance(meta.get("steps"), list) else []
                if steps:
                    lines.append("")
                    lines.append("### Tool steps")
                    for step in steps:
                        if isinstance(step, dict):
                            lines.append("- %s · %s" % (step.get("tool") or "?",
                                                          "error" if step.get("is_error") else "ok"))
                lines.append("")
            resp = Response("\n".join(lines) + "\n", mimetype="text/markdown")
        resp.headers["Content-Disposition"] = 'attachment; filename="%s"' % filename
        resp.headers["Cache-Control"] = "no-store"
        return _attach_guest(resp, new_guest)

    def conversation_import():
        owner, _user, new_guest = _owner_ok()
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return _attach_guest(_err("JSON body required")[0], new_guest), 400
        data = body.get("data") if isinstance(body.get("data"), dict) else body
        conv = data.get("conversation") if isinstance(data.get("conversation"), dict) else data
        if not isinstance(conv, dict):
            return _attach_guest(_err("conversation payload is required")[0], new_guest), 400
        messages = conv.get("messages") if isinstance(conv.get("messages"), list) else []
        if len(messages) > 500:
            return _attach_guest(_err("too many messages to import (max 500)")[0], new_guest), 400
        project_id = str(body.get("project_id") or "").strip()
        def _import():
            project = (store.get_project(owner, project_id) if project_id
                       else store.ensure_default_project(owner))
            created = store.create_conversation(
                owner, project["id"], body.get("title") or conv.get("title") or "Imported conversation")
            for item in messages:
                if not isinstance(item, dict):
                    continue
                role = str(item.get("role") or "assistant")
                if role not in ("user", "assistant", "system"):
                    continue
                meta = item.get("meta") if isinstance(item.get("meta"), dict) else {}
                store.append_message(owner, created["id"], role, item.get("content") or "", meta)
            return {"conversation": store.get_conversation_detail(owner, created["id"])}
        return _call(_import, owner, new_guest)

    def conversation_item(conversation_id: str):
        owner, _user, new_guest = _owner_ok()
        if request.method == "GET":
            return _call(lambda: {"conversation": store.get_conversation_detail(owner, conversation_id)},
                         owner, new_guest)
        if request.method == "PATCH":
            body = request.get_json(silent=True) or {}
            return _call(lambda: {"conversation": store.update_conversation(owner, conversation_id, body)},
                         owner, new_guest)
        if request.method == "DELETE":
            return _call(lambda: store.delete_conversation(owner, conversation_id), owner, new_guest)
        return _attach_guest(_err("method not allowed", 405, "method_not_allowed")[0], new_guest), 405

    def conversation_plan(conversation_id: str):
        owner, _user, new_guest = _owner_ok()
        if request.method == "GET":
            return _call(lambda: {"plan_state": store.get_plan_state(owner, conversation_id)},
                         owner, new_guest)
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return _attach_guest(_err("expected object")[0], new_guest), 400
        try:
            if body.get("approve") is True:
                state = store.set_plan_state(owner, conversation_id, active=False, status="approved")
            elif body.get("active") is True:
                state = store.set_plan_state(owner, conversation_id, active=True, status="planning")
            elif body.get("active") is False or body.get("reset") is True:
                state = store.set_plan_state(owner, conversation_id, active=False, status="idle")
            else:
                return _attach_guest(_err("send active:true/false or approve:true")[0], new_guest), 400
        except WorkspaceError as exc:
            resp, status = _err(exc.message, exc.status, exc.code)
            return _attach_guest(resp, new_guest), status
        return _call(lambda: {"plan_state": state}, owner, new_guest)

    def conversation_events(conversation_id: str):
        owner, _user, new_guest = _owner_ok()
        try:
            after = int(request.args.get("after", 0) or 0)
            limit = int(request.args.get("limit", 2000) or 2000)
        except (TypeError, ValueError):
            return _attach_guest(_err("invalid after/limit")[0], new_guest), 400
        return _call(lambda: {
            "conversation_id": conversation_id,
            "events": store.list_session_events(owner, conversation_id, after_seq=after, limit=limit),
        }, owner, new_guest)

    app.add_url_rule("/api/agent/workspace/meta", "pvdb_agent_workspace_meta", workspace_meta, methods=["GET"])
    app.add_url_rule("/api/agent/recipes", "pvdb_agent_recipes",
                     lambda: jsonify({"ok": True, "recipes": list_recipes()}), methods=["GET"])
    app.add_url_rule("/api/agent/projects", "pvdb_agent_projects", projects_collection, methods=["GET", "POST"])
    app.add_url_rule("/api/agent/projects/<project_id>", "pvdb_agent_project_item", project_item,
                     methods=["GET", "PATCH", "DELETE"])
    app.add_url_rule("/api/agent/conversations", "pvdb_agent_conversations", conversations_collection,
                     methods=["GET", "POST"])
    app.add_url_rule("/api/agent/conversations/search", "pvdb_agent_conversation_search",
                     conversation_search, methods=["GET"])
    app.add_url_rule("/api/agent/conversations/import", "pvdb_agent_conversation_import",
                     conversation_import, methods=["POST"])
    app.add_url_rule("/api/agent/conversations/<conversation_id>/export", "pvdb_agent_conversation_export",
                     conversation_export, methods=["GET"])
    app.add_url_rule("/api/agent/conversations/<conversation_id>/events", "pvdb_agent_conversation_events",
                     conversation_events, methods=["GET"])
    app.add_url_rule("/api/agent/conversations/<conversation_id>/plan", "pvdb_agent_conversation_plan",
                     conversation_plan, methods=["GET", "POST"])
    app.add_url_rule("/api/agent/conversations/<conversation_id>", "pvdb_agent_conversation_item",
                     conversation_item, methods=["GET", "PATCH", "DELETE"])
    return store
