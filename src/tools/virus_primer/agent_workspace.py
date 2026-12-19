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
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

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
            "resolve_virus_name", "virus_profile", "dataset_query", "global_search",
            "get_record", "aggregate_dataset", "cohort_report", "knowledge_query",
            "search_diseases", "get_control_measures", "get_molecular_phylogeny",
            "export_task_result",
        ],
        "default_skills": ["plant-virus-db", "plant-virus-evidence", "plant-virus-workflow"],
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
        "description": "Query, verify and summarize PVDB metadata with 36 read-only tools; no job submission, cancellation or state-changing tools.",
        "description_zh": "使用 36 个只读工具查询、核对和总结 PVDB 元数据；不提交任务、不取消任务、不调用任何改状态工具。",
        "allowed_tools": [
            "api_catalog", "dataset_query", "get_record", "fetch_document", "global_search",
            "resolve_virus_name", "virus_profile", "get_sequence", "aggregate_dataset",
            "cohort_report", "get_structures", "similarity_search", "get_similarity_result",
            "suggest_names", "search_primers", "search_diseases", "get_control_measures",
            "get_molecular_phylogeny", "sequence_stats", "knowledge_query",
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
    return [dict(v) for v in RECIPES.values()]


def get_recipe(key):
    return RECIPES.get(str(key or "").strip().lower())


def _now() -> float:
    return time.time()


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
            cur = conn.execute(
                "DELETE FROM agent_conversations WHERE project_id=? AND owner_key=?", (pid, key))
            deleted_convs = max(0, cur.rowcount)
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
        out = []
        for row in rows:
            item = self._conv_row(row)
            item["message_count"] = int(row["message_count"] or 0)
            item["last_message"] = str(row["last_message"] or "")[:160]
            out.append(item)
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
            conn.execute("DELETE FROM agent_conversations WHERE id=? AND owner_key=?", (cid, key))
            conn.execute("UPDATE agent_projects SET updated_at=? WHERE id=? AND owner_key=?",
                         (_now(), row["project_id"], key))
        return {"deleted": True, "conversation_id": cid, "deleted_messages": deleted_messages}

    # --------------------------------------------------------------- messages
    @staticmethod
    def _trim_meta(meta: Optional[Dict[str, Any]]) -> str:
        if not isinstance(meta, dict):
            return "{}"
        raw = json.dumps(meta, ensure_ascii=False, separators=(",", ":"), default=str)
        if len(raw.encode("utf-8", "replace")) <= MAX_META_BYTES:
            return raw
        slim: Dict[str, Any] = {}
        for k in ("stopped", "tool_calls", "tool_errors", "context", "skills_used", "allowed_tools"):
            if k in meta:
                slim[k] = meta.get(k)
        steps = []
        for s in (meta.get("steps") or [])[:20]:
            if not isinstance(s, dict):
                continue
            step = {k: v for k, v in s.items() if k != "result_preview"}
            step["result_preview"] = str(s.get("result_preview") or "")[:200]
            steps.append(step)
        slim["steps"] = steps
        slim["evidence"] = (meta.get("evidence") or [])[:20] if isinstance(meta.get("evidence"), list) else []
        slim["presentation"] = []
        slim["meta_truncated"] = True
        raw = json.dumps(slim, ensure_ascii=False, separators=(",", ":"), default=str)
        if len(raw.encode("utf-8", "replace")) > MAX_META_BYTES:
            raw = json.dumps({"stopped": meta.get("stopped"), "meta_truncated": True}, ensure_ascii=False)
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

    def history_for_llm(self, owner: str, conversation_id: str, limit: int = 12) -> List[Dict[str, str]]:
        key = _owner_key(owner)
        cid = str(conversation_id)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT role, content, meta_json FROM agent_messages WHERE conversation_id=? AND owner_key=? "
                "AND role IN ('user','assistant') ORDER BY id DESC LIMIT ?",
                (cid, key, max(1, int(limit)))).fetchall()
            rows = list(reversed(rows))
            out: List[Dict[str, str]] = []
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
                    out.append({"role": r["role"], "content": content})
        return out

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
                    cur = conn.execute("DELETE FROM agent_messages WHERE conversation_id=?", (cid,))
                    result["deleted_messages"] += max(0, cur.rowcount)
                    conn.execute("DELETE FROM agent_conversations WHERE id=?", (cid,))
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
                    if not dry_run:
                        conn.execute("DELETE FROM agent_projects WHERE id=?", (pid,))
                    result["deleted_projects"] += 1
            if "agent_uploads" in tables:
                if dry_run:
                    result["deleted_uploads"] = int(conn.execute(
                        "SELECT COUNT(*) FROM agent_uploads WHERE created_at < ?", (cutoff,)).fetchone()[0] or 0)
                else:
                    cur = conn.execute("DELETE FROM agent_uploads WHERE created_at < ?", (cutoff,))
                    result["deleted_uploads"] = max(0, cur.rowcount)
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
                                    tool_names_provider: Optional[Callable[[], List[str]]] = None) -> WorkspaceStore:
    cfg = dict(config) if config is not None else _load_env_config()
    if store is None:
        store = WorkspaceStore(_workspace_db_from_config(cfg))
    try:
        retention_days = float(
            (cfg.get("PVDB_AGENT_HISTORY_DAYS") or os.environ.get("PVDB_AGENT_HISTORY_DAYS") or DEFAULT_HISTORY_DAYS))
    except (TypeError, ValueError):
        retention_days = DEFAULT_HISTORY_DAYS

    def _identity():
        if _pvdb_sso is not None:
            try:
                owner, user, new_guest = _pvdb_sso.owner_and_user(request)
                return owner, user, new_guest
            except Exception:
                pass
        return "web_anonymous", None, None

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
            "history_retention_days": retention_days,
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
            return _call(lambda: store.delete_project(owner, project_id), owner, new_guest)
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

    app.add_url_rule("/api/agent/workspace/meta", "pvdb_agent_workspace_meta", workspace_meta, methods=["GET"])
    app.add_url_rule("/api/agent/recipes", "pvdb_agent_recipes",
                     lambda: jsonify({"ok": True, "recipes": list_recipes()}), methods=["GET"])
    app.add_url_rule("/api/agent/projects", "pvdb_agent_projects", projects_collection, methods=["GET", "POST"])
    app.add_url_rule("/api/agent/projects/<project_id>", "pvdb_agent_project_item", project_item,
                     methods=["GET", "PATCH", "DELETE"])
    app.add_url_rule("/api/agent/conversations", "pvdb_agent_conversations", conversations_collection,
                     methods=["GET", "POST"])
    app.add_url_rule("/api/agent/conversations/import", "pvdb_agent_conversation_import",
                     conversation_import, methods=["POST"])
    app.add_url_rule("/api/agent/conversations/<conversation_id>/export", "pvdb_agent_conversation_export",
                     conversation_export, methods=["GET"])
    app.add_url_rule("/api/agent/conversations/<conversation_id>", "pvdb_agent_conversation_item",
                     conversation_item, methods=["GET", "PATCH", "DELETE"])
    return store
