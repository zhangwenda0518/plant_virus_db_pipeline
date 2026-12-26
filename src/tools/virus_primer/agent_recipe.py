# -*- coding: utf-8 -*-
"""Deterministic workflow recipes with bounded Agent steps.

A workflow recipe is a small server-owned JSON contract:

    {"key": "...", "inputs": [...],
     "steps": [{"id": "stats", "type": "tool", "tool": "sequence_stats",
                "args": {"sequences": "{{input.fasta}}"}},
               {"id": "summary", "type": "agent", "prompt": "...",
                "allowed_tools": []}]}

Tool steps execute registered tools directly (with the normal mutating-tool
confirmation gate); Agent steps run the existing bounded AgentLoop with a
recipe-owned tool whitelist.  Runs are stored per owner in SQLite so every
step, tool, error and confirmation is auditable and resumable.

A step may also be a parallel group (same row = concurrent, rows = serial)::

    {"id": "evidence", "parallel": [
        {"id": "profile", "type": "tool", "tool": "virus_profile",
         "args": {"name": "{{input.virus}}"}},
        {"id": "knowledge", "type": "tool", "tool": "knowledge_search",
         "args": {"query": "{{input.virus}} hosts", "limit": 6}}]}

Users can compose and save their own workflows per owner (agent_custom_workflows)
and run them with SSE step updates (``stream: true`` or
``GET /api/agent/workflows/runs/<run_id>/events``).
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
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from flask import Response, jsonify, request

_MODULE_DIR = Path(__file__).resolve().parent
_TOOLS_DIR = _MODULE_DIR.parent.parent.parent / "src/web/tools"
if _TOOLS_DIR.is_dir() and str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

from agent_runtime.agent_loop import AgentLoop, LLMError  # noqa: E402
from agent_runtime.registry import CallContext  # noqa: E402

try:
    import pvdb_sso as _pvdb_sso  # type: ignore
except Exception:  # pragma: no cover
    _pvdb_sso = None

MAX_INPUT_CHARS = 2000000
MAX_STEPS = 12
MAX_PARALLEL_CHILDREN = 8
MAX_WORKFLOW_STEPS = 24
MAX_CUSTOM_WORKFLOWS = 30
MAX_WORKFLOW_INPUTS = 10
TOKEN_RE = re.compile(r"\{\{([A-Za-z0-9_.\-]+)\}\}")
WORKFLOW_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,48}$")
STEP_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")
INPUT_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,31}$")
TERMINAL_RUN_STATUSES = ("completed", "failed", "confirmation_required")

WORKFLOWS = {
    "virus_profile_qa": {
        "key": "virus_profile_qa",
        "title": "Virus profile Q&A",
        "title_zh": "病毒档案问答",
        "description": ("Resolve a virus name, fetch the curated cross-module profile and knowledge "
                        "passages, then write a cited brief from backend evidence."),
        "stage": "core",
        "research_examples": [
            "番茄黄化曲叶病毒（TYLCV）的宿主、传播介体和分布是什么？",
            "What is known about Cucumber mosaic virus (CMV) hosts, vectors and control measures?",
        ],
        "inputs": [
            {"key": "virus", "label": "Virus name (common or ICTV)", "type": "text",
             "required": True, "max_chars": 200},
        ],
        "steps": [
            {"id": "resolve", "type": "tool", "tool": "resolve_virus_name",
             "args": {"query": "{{input.virus}}"}},
            {"id": "profile", "type": "tool", "tool": "virus_profile",
             "args": {"name": "{{input.virus}}"}},
            {"id": "knowledge", "type": "tool", "tool": "knowledge_search",
             "args": {"query": "{{input.virus}} hosts vectors distribution symptoms control",
                      "limit": 6}},
            {"id": "summary", "type": "agent", "allowed_tools": [], "max_steps": 1,
             "prompt": ("Write a concise evidence-grounded virus profile answer for the requested virus "
                        "using ONLY the deterministic step results above. Cover: (1) canonical "
                        "name/identity, (2) hosts and vectors with the tool-provided counts, (3) genome, "
                        "disease and control facts from the profile/knowledge passages, (4) limits. Copy "
                        "numbers exactly as returned and state the dataset ids and snapshot date. "
                        "Distinguish curated PVDP records from literature passages. If a section is empty, "
                        "say it was not found in this snapshot, not that it does not exist. Never invent "
                        "counts, citations, hosts or vectors.")},
        ],
    },
    "dataset_compare": {
        "key": "dataset_compare",
        "title": "Dataset comparison (backend counts)",
        "title_zh": "数据集比较（后端统计）",
        "description": ("Deterministic count comparison of two PVDP tables over a shared key "
                        "(shared / left_only / right_only), then a cited summary."),
        "stage": "core",
        "research_examples": [
            "比较 literature.papers 与 literature.curated 在 2020 年按 PMID 的重叠情况",
            "Compare reference.sequences and reference.complete by Accession (no filter)",
        ],
        "inputs": [
            {"key": "dataset", "label": "Left dataset (e.g. literature.papers)", "type": "text",
             "required": True, "max_chars": 120, "default": "literature.papers"},
            {"key": "compare", "label": "Right dataset (e.g. literature.curated)", "type": "text",
             "required": True, "max_chars": 120, "default": "literature.curated"},
            {"key": "keys", "label": "Shared key columns (JSON array, e.g. [\"pmid\"])", "type": "text",
             "required": True, "max_chars": 200, "format": "json", "default": "[\"pmid\"]"},
            {"key": "filters", "label": "Exact filters (JSON object, e.g. {\"Year\":\"2020\"}; {} for none)",
             "type": "text", "required": False, "max_chars": 1000, "format": "json", "default": "{}"},
            {"key": "denominator", "label": "Denominator: selected or table", "type": "text",
             "required": False, "max_chars": 16, "default": "selected"},
        ],
        "steps": [
            {"id": "compare_counts", "type": "tool", "tool": "pvdp_dictionary",
             "args": {"dataset": "{{input.dataset}}", "compare": "{{input.compare}}",
                      "keys": "{{input.keys}}", "filters": "{{input.filters}}",
                      "denominator": "{{input.denominator}}"}},
            {"id": "summary", "type": "agent", "allowed_tools": [], "max_steps": 1,
             "prompt": ("Explain this backend-computed table comparison using ONLY the deterministic "
                        "step result. Report shared, left_only and right_only exactly as returned; "
                        "include the dataset pair, key columns, filters, denominator, per-table "
                        "selected/distinct counts and snapshot. Never infer species or biological meaning "
                        "from row counts; a key value is an identifier, not a count of independent studies. "
                        "If a denominator is zero or the comparison is empty, say so explicitly instead "
                        "of computing a percentage.")},
        ],
    },
    "sequence_prescreen": {
        "key": "sequence_prescreen",
        "title": "Sequence pre-screen (stats + similarity)",
        "title_zh": "序列初筛（统计 + 相似性）",
        "description": ("Backend sequence statistics followed by a reference similarity search; "
                        "explains hits as screening evidence only."),
        "stage": "core",
        "research_examples": [
            "对这段 FASTA 做序列初筛：长度、GC、ORF 和最接近的参考序列",
            "Screen this viral contig: basic stats first, then BLAST hits against the reference",
        ],
        "inputs": [
            {"key": "fasta", "label": "FASTA", "type": "textarea", "required": True,
             "max_chars": 400000},
            {"key": "task", "label": "Similarity task (blastn/megablast/dc-megablast/blastp)",
             "type": "text", "required": False, "max_chars": 20, "default": "blastn"},
        ],
        "steps": [
            {"id": "stats", "type": "tool", "tool": "sequence_stats",
             "args": {"sequences": "{{input.fasta}}"}},
            {"id": "similarity", "type": "tool", "tool": "similarity_search",
             "args": {"sequences": "{{input.fasta}}", "task": "{{input.task}}",
                      "max_hits": 25, "wait_seconds": 0}},
            {"id": "summary", "type": "agent", "allowed_tools": [], "max_steps": 1,
             "prompt": ("Report a sequence pre-screen using ONLY the deterministic step results. "
                        "First give record count, length range, GC range, ambiguous bases and ORFs from "
                        "sequence_stats (state that statistics are not a taxonomic diagnosis). Then report "
                        "the similarity search status, search_id, outcome and hit count exactly as returned; "
                        "if still pending/failed, tell the user to call get_similarity_result(search_id) or "
                        "retry, and never invent hits. If hits were returned, summarize only the returned top "
                        "hits (identity/e-value/subject), label them as screening evidence, not a diagnosis, "
                        "and state the snapshot/limits. Do not recompute or estimate statistics.")},
        ],
    },
    "sequence_stats_report": {
        "key": "sequence_stats_report",
        "title": "Sequence statistics report",
        "title_zh": "序列统计报告",
        "description": "Deterministic FASTA statistics followed by an Agent-written interpretation.",
        "inputs": [{"key": "fasta", "label": "FASTA", "type": "textarea", "required": True,
                    "max_chars": 400000}],
        "steps": [
            {"id": "stats", "type": "tool", "tool": "sequence_stats",
             "args": {"sequences": "{{input.fasta}}"}},
            {"id": "summary", "type": "agent", "allowed_tools": [], "max_steps": 1,
             "prompt": ("Write a concise interpretation of the sequence statistics in the "
                        "previous step. Mention record count, length range, GC range, ambiguous "
                        "bases and ORFs; state that statistics are not a taxonomic diagnosis.")},
        ],
    },
    "sequence_to_primers": {
        "key": "sequence_to_primers",
        "title": "Sequence → statistics → primer design",
        "title_zh": "序列 → 统计 → 引物设计",
        "description": "Run deterministic statistics, submit a confirmed primer design job, then summarize it.",
        "inputs": [
            {"key": "fasta", "label": "FASTA", "type": "textarea", "required": True,
             "max_chars": 400000},
            {"key": "species", "label": "Species (optional)", "type": "text", "required": False,
             "max_chars": 80},
        ],
        "steps": [
            {"id": "stats", "type": "tool", "tool": "sequence_stats",
             "args": {"sequences": "{{input.fasta}}"}},
            {"id": "design", "type": "tool", "tool": "design_primers",
             "args": {"fasta": "{{input.fasta}}", "species": "{{input.species}}",
                      "mode": "PCR", "num_pairs": 5}},
            {"id": "summary", "type": "agent", "allowed_tools": [], "max_steps": 1,
             "prompt": ("Summarize the statistics and the primer-design submission result. "
                        "Keep the job ID/status/result links, and remind the user that designs "
                        "are computational and require wet-lab validation.")},
        ],
    },
    "sequence_similarity_report": {
        "key": "sequence_similarity_report",
        "title": "Sequence similarity report",
        "title_zh": "序列相似性报告",
        "description": "Run deterministic statistics and a similarity search, then interpret the evidence.",
        "inputs": [{"key": "fasta", "label": "FASTA", "type": "textarea", "required": True,
                    "max_chars": 400000}],
        "steps": [
            {"id": "stats", "type": "tool", "tool": "sequence_stats",
             "args": {"sequences": "{{input.fasta}}"}},
            {"id": "similarity", "type": "tool", "tool": "similarity_search",
             "args": {"sequences": "{{input.fasta}}", "task": "blastn", "max_hits": 25}},
            {"id": "summary", "type": "agent", "allowed_tools": [], "max_steps": 1,
             "prompt": ("Explain the statistics and similarity result. If the search is still "
                        "pending, report its search_id and status and do not invent hits.")},
        ],
    },
    "virus_brief": {
        "key": "virus_brief",
        "title": "Evidence-tiered virus brief",
        "title_zh": "证据分级病毒简报",
        "description": "Resolve a virus profile and knowledge evidence, then write a cited brief.",
        "inputs": [{"key": "virus", "label": "Virus name", "type": "text", "required": True,
                    "max_chars": 200}],
        "steps": [
            {"id": "profile", "type": "tool", "tool": "virus_profile",
             "args": {"name": "{{input.virus}}"}},
            {"id": "knowledge", "type": "tool", "tool": "knowledge_query",
             "args": {"query": "Provide evidence and literature context for {{input.virus}}",
                      "deep": False}},
            {"id": "brief", "type": "agent", "allowed_tools": [], "max_steps": 1,
             "prompt": ("Write an evidence-tiered brief from the profile and knowledge results. "
                        "Separate curated records, GenBank records, literature mentions and "
                        "predictions; cite snapshot/provenance and state coverage limits.")},
        ],
    },
}


def list_workflows():
    workflows = [json.loads(json.dumps(v)) for v in WORKFLOWS.values()]
    if str(os.environ.get("PVDB_AGENT_CORE_FLOWS_ONLY", "")).strip().lower() in (
            "1", "true", "yes", "on"):
        workflows = [w for w in workflows if w.get("stage") == "core"]
    return workflows


def get_workflow(key):
    return WORKFLOWS.get(str(key or "").strip().lower())


# Starter orchestration templates (loaded into the canvas; not runnable until
# the user saves them as a custom workflow).
ORCHESTRATION_TEMPLATES = [
    {
        "key": "tpl_virus_profile_parallel",
        "template": True,
        "title": "Virus profile · parallel evidence",
        "title_zh": "病毒档案 · 并行取证",
        "description": ("Resolve the virus name, fetch its curated profile and search knowledge "
                        "passages in parallel, then let an Agent step write a cited brief."),
        "inputs": [
            {"key": "virus", "label": "Virus name (common or ICTV)", "type": "text",
             "required": True, "max_chars": 200, "example": "TYLCV"},
        ],
        "steps": [
            {"id": "evidence", "parallel": [
                {"id": "resolve", "type": "tool", "tool": "resolve_virus_name",
                 "args": {"query": "{{input.virus}}"}},
                {"id": "profile", "type": "tool", "tool": "virus_profile",
                 "args": {"name": "{{input.virus}}"}},
                {"id": "knowledge", "type": "tool", "tool": "knowledge_search",
                 "args": {"query": "{{input.virus}} hosts vectors distribution symptoms control",
                          "limit": 6}},
            ]},
            {"id": "summary", "type": "agent", "allowed_tools": [], "max_steps": 1,
             "prompt": ("Write a concise evidence-grounded virus profile answer for the requested virus "
                        "using ONLY the deterministic step results above. Cover: (1) canonical "
                        "name/identity, (2) hosts and vectors with the tool-provided counts, (3) genome, "
                        "disease and control facts from the profile/knowledge passages, (4) limits. Copy "
                        "numbers exactly as returned and state the dataset ids and snapshot date. "
                        "Distinguish curated PVDP records from literature passages. If a section is empty, "
                        "say it was not found in this snapshot, not that it does not exist. Never invent "
                        "counts, citations, hosts or vectors.")},
        ],
    },
    {
        "key": "tpl_sequence_prescreen_parallel",
        "template": True,
        "title": "Sequence pre-screen · parallel stats + similarity",
        "title_zh": "序列初筛 · 并行统计与相似性",
        "description": ("Run sequence statistics and a reference similarity search concurrently, "
                        "then explain hits as screening evidence only."),
        "inputs": [
            {"key": "fasta", "label": "FASTA", "type": "textarea", "required": True,
             "max_chars": 400000,
             "example": ">contig1\nATGGCCATTGTAATGGGCCGCTGAAAGGGTGCCCGATAG"},
            {"key": "task", "label": "Similarity task (blastn/megablast/dc-megablast/blastp)",
             "type": "text", "required": False, "max_chars": 20, "default": "blastn"},
        ],
        "steps": [
            {"id": "screen", "parallel": [
                {"id": "stats", "type": "tool", "tool": "sequence_stats",
                 "args": {"sequences": "{{input.fasta}}"}},
                {"id": "similarity", "type": "tool", "tool": "similarity_search",
                 "args": {"sequences": "{{input.fasta}}", "task": "{{input.task}}",
                          "max_hits": 25, "wait_seconds": 0}},
            ]},
            {"id": "summary", "type": "agent", "allowed_tools": [], "max_steps": 1,
             "prompt": ("Report a sequence pre-screen using ONLY the deterministic step results above. "
                        "First give record count, length range, GC range, ambiguous bases and ORFs from "
                        "sequence_stats (state that statistics are not a taxonomic diagnosis). Then report "
                        "the similarity search status, search_id, outcome and hit count exactly as returned; "
                        "if still pending/failed, tell the user to call get_similarity_result(search_id) or "
                        "retry, and never invent hits. If hits were returned, summarize only the returned top "
                        "hits (identity/e-value/subject), label them as screening evidence, not a diagnosis, "
                        "and state the snapshot/limits. Do not recompute or estimate statistics.")},
        ],
    },
]

# Starter templates are also runnable directly (e.g. from the composer scenario
# cards) under their tpl_* keys; they are not counted as "core" flows.
for _tpl in ORCHESTRATION_TEMPLATES:
    _tpl.setdefault("stage", "template")
    WORKFLOWS[_tpl["key"]] = _tpl


def _normalize_input_spec(raw):
    if not isinstance(raw, dict):
        raise WorkflowError("workflow inputs must be objects")
    key = str(raw.get("key") or "").strip()
    if not INPUT_KEY_RE.match(key):
        raise WorkflowError("invalid workflow input key: %r" % (key or ""))
    itype = str(raw.get("type") or "text").strip().lower()
    if itype not in ("text", "textarea"):
        raise WorkflowError("input %s has unsupported type" % key)
    try:
        max_chars = int(raw.get("max_chars") or (400000 if itype == "textarea" else 2000))
    except (TypeError, ValueError):
        max_chars = 400000 if itype == "textarea" else 2000
    spec = {"key": key, "label": str(raw.get("label") or key)[:120], "type": itype,
            "required": bool(raw.get("required")),
            "max_chars": max(1, min(MAX_INPUT_CHARS, max_chars))}
    if raw.get("default") is not None:
        default = raw.get("default")
        if not isinstance(default, (str, int, float, bool, list, dict)):
            default = str(default)
        spec["default"] = default
    if str(raw.get("format") or "").strip().lower() == "json":
        spec["format"] = "json"
    return spec


def _normalize_step_spec(raw, index, seen_ids, *, allow_parallel=True):
    if not isinstance(raw, dict):
        raise WorkflowError("workflow steps must be objects")
    if "parallel" in raw:
        if not allow_parallel:
            raise WorkflowError("nested parallel groups are not supported")
        group = raw.get("parallel")
        if not isinstance(group, list) or len(group) < 2:
            raise WorkflowError("parallel group step %d needs at least 2 child steps" % index)
        if len(group) > MAX_PARALLEL_CHILDREN:
            raise WorkflowError("parallel group step %d has too many child steps" % index)
        gid = str(raw.get("id") or "").strip() or ("group_%d" % index)
        if not STEP_ID_RE.match(gid) or gid in seen_ids:
            raise WorkflowError("invalid or duplicate step id: %r" % gid)
        seen_ids.add(gid)
        children = [_normalize_step_spec(child, index, seen_ids, allow_parallel=False)
                    for child in group]
        return {"id": gid, "parallel": children}
    stype = str(raw.get("type") or "").strip().lower()
    if stype not in ("tool", "agent"):
        raise WorkflowError("step type must be tool, agent, or parallel")
    sid = str(raw.get("id") or "").strip()
    if not STEP_ID_RE.match(sid):
        raise WorkflowError("invalid step id: %r" % (sid or ""))
    if sid in seen_ids:
        raise WorkflowError("duplicate step id: %r" % sid)
    seen_ids.add(sid)
    out = {"id": sid, "type": stype}
    if stype == "tool":
        tool = str(raw.get("tool") or "").strip()
        if not tool:
            raise WorkflowError("tool step %s requires a tool name" % sid)
        out["tool"] = tool[:80]
        args = raw.get("args")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise WorkflowError("step %s args must be an object" % sid)
        if len(json.dumps(args, ensure_ascii=False, default=str)) > 8000:
            raise WorkflowError("step %s args are too large" % sid)
        out["args"] = args
    else:
        prompt = str(raw.get("prompt") or "")
        if not prompt.strip():
            raise WorkflowError("agent step %s requires a prompt" % sid)
        if len(prompt) > 8000:
            raise WorkflowError("agent step %s prompt is too long" % sid)
        out["prompt"] = prompt
        allowed = raw.get("allowed_tools") or []
        if not isinstance(allowed, list):
            raise WorkflowError("agent step %s allowed_tools must be a list" % sid)
        out["allowed_tools"] = [str(n)[:80] for n in allowed if str(n).strip()][:16]
        try:
            max_steps = int(raw.get("max_steps") or 1)
        except (TypeError, ValueError):
            max_steps = 1
        out["max_steps"] = max(1, min(4, max_steps))
    if "cache" in raw:
        out["cache"] = bool(raw.get("cache"))
    return out


def normalize_workflow_definition(raw, *, key=None):
    """Validate and sanitise a user-composed workflow definition."""
    if not isinstance(raw, dict):
        raise WorkflowError("workflow definition must be an object")
    wf_key = str(key or raw.get("key") or "").strip().lower()
    if wf_key and not WORKFLOW_KEY_RE.match(wf_key):
        raise WorkflowError("invalid workflow key: %r" % wf_key)
    if not wf_key:
        wf_key = "custom_" + uuid.uuid4().hex[:10]
    if wf_key in WORKFLOWS:
        raise WorkflowError("workflow key conflicts with a built-in workflow",
                            409, "workflow_key_conflict")
    inputs_raw = raw.get("inputs") or []
    if not isinstance(inputs_raw, list):
        raise WorkflowError("workflow inputs must be a list")
    if len(inputs_raw) > MAX_WORKFLOW_INPUTS:
        raise WorkflowError("too many workflow inputs (max %d)" % MAX_WORKFLOW_INPUTS)
    inputs = []
    seen_inputs = set()
    for item in inputs_raw:
        spec = _normalize_input_spec(item)
        if spec["key"] in seen_inputs:
            raise WorkflowError("duplicate input key: %s" % spec["key"])
        seen_inputs.add(spec["key"])
        inputs.append(spec)
    steps_raw = raw.get("steps")
    if not isinstance(steps_raw, list) or not steps_raw:
        raise WorkflowError("workflow needs at least one step")
    if len(steps_raw) > MAX_STEPS:
        raise WorkflowError("workflow has too many steps (max %d)" % MAX_STEPS)
    seen_ids = set()
    steps = []
    total = 0
    for index, spec_raw in enumerate(steps_raw):
        spec = _normalize_step_spec(spec_raw, index, seen_ids)
        total += len(spec.get("parallel") or [spec])
        steps.append(spec)
    if total > MAX_WORKFLOW_STEPS:
        raise WorkflowError("workflow has too many total steps (max %d)" % MAX_WORKFLOW_STEPS)
    return {"key": wf_key,
            "title": str(raw.get("title") or "").strip()[:160] or "Custom orchestration",
            "title_zh": str(raw.get("title_zh") or "").strip()[:160],
            "description": str(raw.get("description") or "").strip()[:1200],
            "inputs": inputs, "steps": steps}


def _workflow_snapshot(workflow):
    return json.loads(json.dumps(workflow, ensure_ascii=False, default=str))


def _extract_json_object(text):
    raw = str(text or "").strip()
    if not raw:
        return None
    candidates = []
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.S | re.I)
    if fenced:
        candidates.append(fenced.group(1))
    candidates.append(raw)
    start, end = raw.find("{"), raw.rfind("}")
    if start != -1 and end > start:
        candidates.append(raw[start:end + 1])
    for cand in candidates:
        try:
            obj = json.loads(cand)
        except ValueError:
            continue
        if isinstance(obj, dict):
            return obj
    return None


class RunEventHub:
    """In-process pub/sub buffer for live workflow run progress."""

    MAX_EVENTS = 1000

    def __init__(self):
        self._cond = threading.Condition()
        self._events = []
        self._seq = 0
        self._done = False

    def publish(self, event):
        with self._cond:
            self._seq += 1
            item = dict(event)
            item["seq"] = self._seq
            self._events.append(item)
            if len(self._events) > self.MAX_EVENTS:
                del self._events[:len(self._events) - self.MAX_EVENTS]
            self._cond.notify_all()

    def mark_done(self):
        with self._cond:
            self._done = True
            self._cond.notify_all()

    def wait(self, after_seq, timeout):
        with self._cond:
            if not self._done:
                pending = any(int(e.get("seq") or 0) > after_seq for e in self._events)
                if not pending:
                    self._cond.wait(timeout)
            events = [dict(e) for e in self._events if int(e.get("seq") or 0) > after_seq]
            return events, self._done


_RUN_HUBS = {}
_RUN_HUBS_LOCK = threading.Lock()


def _new_run_hub(run_id):
    hub = RunEventHub()
    with _RUN_HUBS_LOCK:
        _RUN_HUBS[run_id] = hub
        if len(_RUN_HUBS) > 256:
            for old in list(_RUN_HUBS.keys())[:64]:
                if old != run_id:
                    _RUN_HUBS.pop(old, None)
    return hub


def _get_run_hub(run_id):
    with _RUN_HUBS_LOCK:
        return _RUN_HUBS.get(run_id)


def _drop_run_hub(run_id):
    with _RUN_HUBS_LOCK:
        _RUN_HUBS.pop(run_id, None)


def _sse_line(event):
    try:
        payload = json.dumps(event, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        payload = json.dumps({"type": "error", "message": "event serialization failed"})
    return "data: " + payload + "\n\n"


def _owner_key(owner):
    return hashlib.sha256(str(owner or "web_anonymous").encode("utf-8", "replace")).hexdigest()[:32]


class WorkflowError(Exception):
    def __init__(self, message, status=400, code="invalid_request"):
        super().__init__(message)
        self.message = message
        self.status = int(status)
        self.code = code


class RunStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self._connect() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS agent_workflow_runs ("
                "run_id TEXT PRIMARY KEY, owner_key TEXT NOT NULL, project_id TEXT, "
                "workflow_key TEXT NOT NULL, status TEXT NOT NULL, inputs_json TEXT NOT NULL, "
                "steps_json TEXT NOT NULL, pending_step INTEGER, created_at REAL NOT NULL, "
                "updated_at REAL NOT NULL, error TEXT)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_workflow_owner "
                         "ON agent_workflow_runs(owner_key, updated_at)")
            cols = {r[1] for r in conn.execute("PRAGMA table_info(agent_workflow_runs)")}
            if "conversation_id" not in cols:
                conn.execute("ALTER TABLE agent_workflow_runs ADD COLUMN conversation_id TEXT NOT NULL DEFAULT ''")
            if "saved_at" not in cols:
                conn.execute("ALTER TABLE agent_workflow_runs ADD COLUMN saved_at REAL")
            if "workflow_json" not in cols:
                conn.execute("ALTER TABLE agent_workflow_runs ADD COLUMN workflow_json TEXT NOT NULL DEFAULT ''")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS agent_custom_workflows ("
                "owner_key TEXT NOT NULL, workflow_key TEXT NOT NULL, "
                "definition_json TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL, "
                "PRIMARY KEY(owner_key, workflow_key))")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS agent_workflow_journal ("
                "owner_key TEXT NOT NULL, journal_key TEXT NOT NULL, run_id TEXT NOT NULL, "
                "workflow_key TEXT NOT NULL, step_id TEXT NOT NULL DEFAULT '', "
                "tool TEXT NOT NULL DEFAULT '', status TEXT NOT NULL, "
                "data_json TEXT NOT NULL DEFAULT '{}', created_at REAL NOT NULL, "
                "updated_at REAL NOT NULL, PRIMARY KEY(owner_key, journal_key))")

    def _connect(self):
        conn = sqlite3.connect(str(self.path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=10000")
        try:
            conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.DatabaseError:
            pass
        return conn

    def create(self, owner, project_id, workflow_key, inputs, conversation_id="",
               workflow_def=None):
        run_id = "wfr_" + uuid.uuid4().hex
        now = time.time()
        workflow_json = (json.dumps(workflow_def, ensure_ascii=False, default=str)
                         if workflow_def else "")
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO agent_workflow_runs(run_id,owner_key,project_id,workflow_key,status,"
                "inputs_json,steps_json,pending_step,created_at,updated_at,error,conversation_id,"
                "workflow_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (run_id, _owner_key(owner), project_id or "", workflow_key, "running",
                 json.dumps(inputs, ensure_ascii=False), "[]", None, now, now, "",
                 str(conversation_id or ""), workflow_json))
        return run_id

    def journal_get(self, owner, journal_key):
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_workflow_journal WHERE owner_key=? AND journal_key=?",
                (_owner_key(owner), str(journal_key))).fetchone()
        if row is None:
            return None
        try:
            data = json.loads(row["data_json"] or "{}")
        except (TypeError, ValueError):
            data = {}
        return {"journal_key": row["journal_key"], "run_id": row["run_id"],
                "workflow_key": row["workflow_key"], "step_id": row["step_id"],
                "tool": row["tool"], "status": row["status"], "data": data,
                "updated_at": float(row["updated_at"] or 0)}

    def journal_put(self, owner, journal_key, run_id, workflow_key, step_id, tool,
                    status, data):
        now = time.time()
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO agent_workflow_journal(owner_key, journal_key, run_id, workflow_key, "
                "step_id, tool, status, data_json, created_at, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(owner_key, journal_key) DO UPDATE SET "
                "run_id=excluded.run_id, status=excluded.status, data_json=excluded.data_json, "
                "updated_at=excluded.updated_at",
                (_owner_key(owner), str(journal_key), str(run_id), str(workflow_key),
                 str(step_id or ""), str(tool or ""), str(status),
                 json.dumps(data if data is not None else {}, ensure_ascii=False, default=str),
                 now, now))

    def mark_saved(self, owner, run_id):
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE agent_workflow_runs SET saved_at=? WHERE run_id=? AND owner_key=?",
                (time.time(), str(run_id), _owner_key(owner)))

    # --- per-owner custom workflow definitions (user-composed orchestrations) ---

    def save_custom(self, owner, workflow):
        owner_key = _owner_key(owner)
        now = time.time()
        blob = json.dumps(workflow, ensure_ascii=False, default=str)
        with self._lock, self._connect() as conn:
            exists = conn.execute(
                "SELECT created_at FROM agent_custom_workflows WHERE owner_key=? AND workflow_key=?",
                (owner_key, workflow["key"])).fetchone()
            if exists is None:
                count = conn.execute(
                    "SELECT COUNT(*) FROM agent_custom_workflows WHERE owner_key=?",
                    (owner_key,)).fetchone()[0]
                if int(count) >= MAX_CUSTOM_WORKFLOWS:
                    raise WorkflowError("too many custom workflows (max %d)" % MAX_CUSTOM_WORKFLOWS,
                                        409, "too_many_workflows")
                conn.execute(
                    "INSERT INTO agent_custom_workflows(owner_key,workflow_key,definition_json,"
                    "created_at,updated_at) VALUES(?,?,?,?,?)",
                    (owner_key, workflow["key"], blob, now, now))
            else:
                conn.execute(
                    "UPDATE agent_custom_workflows SET definition_json=?, updated_at=? "
                    "WHERE owner_key=? AND workflow_key=?",
                    (blob, now, owner_key, workflow["key"]))
        return workflow

    def list_custom(self, owner):
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT definition_json FROM agent_custom_workflows WHERE owner_key=? "
                "ORDER BY updated_at DESC", (_owner_key(owner),)).fetchall()
        out = []
        for row in rows:
            try:
                item = json.loads(row["definition_json"] or "{}")
            except ValueError:
                continue
            if isinstance(item, dict) and item.get("steps"):
                item["custom"] = True
                out.append(item)
        return out

    def get_custom(self, owner, key):
        with self._connect() as conn:
            row = conn.execute(
                "SELECT definition_json FROM agent_custom_workflows "
                "WHERE owner_key=? AND workflow_key=?",
                (_owner_key(owner), str(key or "").strip().lower())).fetchone()
        if row is None:
            return None
        try:
            item = json.loads(row["definition_json"] or "{}")
        except ValueError:
            return None
        if not isinstance(item, dict) or not item.get("steps"):
            return None
        item["custom"] = True
        item.setdefault("key", str(key or "").strip().lower())
        return item

    def delete_custom(self, owner, key):
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM agent_custom_workflows WHERE owner_key=? AND workflow_key=?",
                (_owner_key(owner), str(key or "").strip().lower()))
            return cur.rowcount > 0

    def list(self, owner, project_id=None, limit=20):
        key = _owner_key(owner)
        limit = max(1, min(100, int(limit or 20)))
        sql = "SELECT * FROM agent_workflow_runs WHERE owner_key=?"
        params = [key]
        if project_id:
            sql += " AND project_id=?"
            params.append(str(project_id))
        sql += " ORDER BY updated_at DESC LIMIT ?"
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [self.row_payload(r) for r in rows]

    def get(self, owner, run_id):
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_workflow_runs WHERE run_id=? AND owner_key=?",
                (str(run_id), _owner_key(owner))).fetchone()
        if row is None:
            raise WorkflowError("workflow run not found", 404, "not_found")
        return row

    def update(self, owner, run_id, status, steps, pending_step=None, error=""):
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE agent_workflow_runs SET status=?, steps_json=?, pending_step=?, "
                "updated_at=?, error=? WHERE run_id=? AND owner_key=?",
                (status, json.dumps(steps, ensure_ascii=False), pending_step, time.time(),
                 str(error or "")[:500], str(run_id), _owner_key(owner)))

    @staticmethod
    def row_payload(row):
        try:
            inputs = json.loads(row["inputs_json"] or "{}")
        except ValueError:
            inputs = {}
        try:
            steps = json.loads(row["steps_json"] or "[]")
        except ValueError:
            steps = []
        keys = set(row.keys())
        workflow = None
        raw_workflow = row["workflow_json"] if "workflow_json" in keys else ""
        if raw_workflow:
            try:
                parsed_workflow = json.loads(raw_workflow)
                if isinstance(parsed_workflow, dict) and parsed_workflow.get("steps"):
                    workflow = parsed_workflow
            except ValueError:
                workflow = None
        cache_hits = 0
        for st in steps:
            if not isinstance(st, dict):
                continue
            if st.get("status") == "cached":
                cache_hits += 1
            for child in st.get("children") or []:
                if isinstance(child, dict) and child.get("status") == "cached":
                    cache_hits += 1
        return {"run_id": row["run_id"], "project_id": row["project_id"] or "",
                "conversation_id": (row["conversation_id"] if "conversation_id" in keys else "") or "",
                "workflow_key": row["workflow_key"], "status": row["status"],
                "inputs": inputs, "steps": steps, "pending_step": row["pending_step"],
                "created_at": float(row["created_at"] or 0),
                "updated_at": float(row["updated_at"] or 0), "error": row["error"] or "",
                "saved_to_conversation": bool(row["saved_at"] if "saved_at" in keys else None),
                "workflow": workflow,
                "cache_hits": cache_hits}


def _lookup(path, inputs, steps):
    parts = str(path or "").split(".")
    value = {"input": inputs, "steps": steps}
    for part in parts:
        if isinstance(value, dict) and part in value:
            value = value[part]
        elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        else:
            return None
    return value


def _resolve(value, inputs, steps):
    if isinstance(value, dict):
        return {k: _resolve(v, inputs, steps) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve(v, inputs, steps) for v in value]
    if not isinstance(value, str):
        return value
    exact = TOKEN_RE.fullmatch(value.strip())
    if exact:
        return _lookup(exact.group(1), inputs, steps)

    def repl(match):
        found = _lookup(match.group(1), inputs, steps)
        if found is None:
            return ""
        if isinstance(found, (dict, list)):
            return json.dumps(found, ensure_ascii=False)
        return str(found)
    return TOKEN_RE.sub(repl, value)


def _clean_inputs(workflow, raw):
    if not isinstance(raw, dict):
        raise WorkflowError("inputs must be an object")
    out = {}
    for spec in workflow.get("inputs") or []:
        key = spec.get("key")
        value = raw.get(key)
        if value is None or (isinstance(value, str) and not value.strip()):
            if spec.get("default") is not None:
                value = spec.get("default")
            elif value is None:
                value = ""
        if spec.get("format") == "json":
            if isinstance(value, (dict, list)):
                parsed = value
            else:
                text = str(value)
                if len(text) > int(spec.get("max_chars") or MAX_INPUT_CHARS):
                    raise WorkflowError("input %s is too long" % key)
                try:
                    parsed = json.loads(text) if text.strip() else {}
                except ValueError:
                    raise WorkflowError("input %s must be valid JSON" % key)
            out[key] = parsed
            continue
        if not isinstance(value, str):
            value = str(value)
        if len(value) > int(spec.get("max_chars") or MAX_INPUT_CHARS):
            raise WorkflowError("input %s is too long" % key)
        if spec.get("required") and not value.strip():
            raise WorkflowError("input %s is required" % key)
        out[key] = value
    return out


def _step_preview(text, limit=600):
    try:
        payload = json.loads(text)
        if isinstance(payload, dict):
            data = payload.get("data")
            if isinstance(data, dict) and "task_id" in data:
                return json.dumps({"task_id": data.get("task_id"), "status": data.get("status"),
                                   "job_id": data.get("job_id"),
                                   "result_url": data.get("result_url")}, ensure_ascii=False)[:limit]
    except (TypeError, ValueError):
        pass
    return str(text or "")[:limit]


def register_agent_workflow_routes(app, *, config=None, make_registry=None,
                                   make_llm=None, workspace_store=None) -> None:
    cfg = dict(config or {})
    state_dir = Path("/var/lib/pvdb-agent") if Path("/var/lib/pvdb-agent").is_dir() else (
        _MODULE_DIR.parent.parent.parent / "src/web/api_gateway" / "agent_runtime")
    tasks_db = str(cfg.get("PVDB_AGENT_TASKS_DB") or os.environ.get("PVDB_AGENT_TASKS_DB")
                   or (state_dir / "agent_chat_tasks.db"))
    runs_db = Path(str(cfg.get("PVDB_AGENT_WORKFLOW_DB") or
                       (Path(tasks_db).parent / "agent_workflow_runs.db")))
    store = RunStore(runs_db)

    from agent_identity import install_privacy, private_identity
    install_privacy(app)

    def _identity():
        owner, _user, new_guest = private_identity(_pvdb_sso)
        return owner, new_guest

    def _attach(resp, guest):
        if guest and _pvdb_sso is not None:
            try:
                _pvdb_sso.set_guest_cookie(resp, guest)
            except Exception:
                pass
        return resp

    def _err(message, status=400, code="invalid_request"):
        return jsonify({"ok": False, "error": message, "code": code}), status

    def _project_policy(owner, project_id):
        if not project_id or workspace_store is None:
            return None, None
        try:
            project = workspace_store.get_project(owner, project_id)
        except Exception as exc:  # WorkspaceError from the project store
            status = getattr(exc, "status", 404)
            code = getattr(exc, "code", "not_found")
            raise WorkflowError(getattr(exc, "message", "project not found"), status, code)
        return project, project.get("allowed_tools")

    def _save_workflow_to_conversation(owner, row, workflow, steps, status, error=""):
        if workspace_store is None:
            return
        keys = set(row.keys())
        cid = (row["conversation_id"] if "conversation_id" in keys else "") or ""
        if not cid or (row["saved_at"] if "saved_at" in keys else None):
            return
        try:
            workspace_store.get_conversation(owner, cid)
            try:
                inputs = json.loads(row["inputs_json"] or "{}")
            except ValueError:
                inputs = {}
            preview = "; ".join("%s=%s" % (k, str(v).replace(chr(10), " ")[:120])
                                for k, v in sorted(inputs.items()))[:400]
            user_text = "Run workflow: %s%s" % (workflow.get("title") or workflow.get("key"),
                                               ("\nInputs: " + preview) if preview else "")
            parts = []
            compact_steps = []
            flat_steps = []
            for step in steps:
                if not isinstance(step, dict):
                    continue
                if isinstance(step.get("children"), list):
                    for child in step["children"]:
                        if isinstance(child, dict):
                            flat_steps.append(child)
                else:
                    flat_steps.append(step)
            for step in flat_steps:
                compact_steps.append({
                    "index": step.get("index"), "id": step.get("id"), "type": step.get("type"),
                    "tool": step.get("tool"), "status": step.get("status"),
                    "is_error": bool(step.get("is_error")), "elapsed_ms": step.get("elapsed_ms"),
                    "result_preview": str(step.get("result_preview") or "")[:400],
                    "answer": str(step.get("answer") or "")[:2000],
                })
                label = step.get("tool") or step.get("id") or step.get("type") or "step"
                if step.get("answer"):
                    parts.append("### %s\n%s" % (label, step.get("answer")))
                elif step.get("status") == "failed":
                    parts.append("- %s: failed (%s)" % (
                        label, (step.get("error") or {}).get("message") if isinstance(step.get("error"), dict) else error))
                elif step.get("result_preview"):
                    parts.append("- %s: %s" % (label, step.get("result_preview")))
            content = ("Workflow **%s** %s." % (workflow.get("title") or workflow.get("key"),
                                                status if status != "completed" else "completed"))
            if error:
                content += " Error: " + str(error)
            if parts:
                content += "\n\n" + "\n\n".join(parts)
            meta = {"workflow_run_id": row["run_id"], "workflow_key": workflow.get("key"),
                    "steps": compact_steps, "stopped": status, "skills_used": []}
            workspace_store.append_message(owner, cid, "user", user_text,
                                           {"workflow_run_id": row["run_id"]})
            workspace_store.append_message(owner, cid, "assistant", content[:12000], meta)
            store.mark_saved(owner, row["run_id"])
        except Exception:
            pass

    def _journal_key(workflow_key, inputs, index, spec, payload, sub=None):
        doc = {"workflow": str(workflow_key), "inputs": inputs,
               "index": int(index), "id": str(spec.get("id") or ""),
               "type": str(spec.get("type") or ""),
               "tool": str(spec.get("tool") or ""), "payload": payload}
        if sub is not None:
            doc["sub"] = int(sub)
        raw = json.dumps(doc, sort_keys=True, ensure_ascii=False, default=str)
        return "wfj_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]

    def _execute(owner, run_id, row, confirm_mutating, resume_steps=None, emit=None):
        workflow = None
        try:
            raw_workflow = row["workflow_json"] if "workflow_json" in row.keys() else ""
        except Exception:
            raw_workflow = ""
        if raw_workflow:
            try:
                parsed = json.loads(raw_workflow)
                if isinstance(parsed, dict) and parsed.get("steps"):
                    workflow = parsed
            except ValueError:
                workflow = None
        if workflow is None:
            workflow = get_workflow(row["workflow_key"]) or store.get_custom(owner, row["workflow_key"])
        if workflow is None:
            raise WorkflowError("workflow definition no longer exists", 404, "unknown_workflow")
        workflow.setdefault("key", row["workflow_key"])
        try:
            inputs = json.loads(row["inputs_json"] or "{}")
        except ValueError:
            inputs = {}
        try:
            steps = json.loads(row["steps_json"] or "[]")
        except ValueError:
            steps = []
        pending = row["pending_step"]
        start = int(pending) if pending is not None else 0
        journal_hits = 0
        if resume_steps is not None and pending is None:
            steps = [dict(st) for st in resume_steps if isinstance(st, dict)]
            start = len(steps)
        registry = make_registry() if make_registry is not None else None
        if registry is None:
            raise WorkflowError("agent registry unavailable", 503, "registry_unavailable")
        project, project_tools = _project_policy(owner, row["project_id"])
        if project_tools is not None:
            project_tools = [str(n) for n in project_tools if registry.get(str(n)) is not None]
        if resume_steps is not None and pending is None:
            pass
        elif start == 0:
            steps = []
        elif pending is not None:
            # The pending record is replaced when the user confirms the step.
            steps = steps[:start]

        state_lock = threading.RLock()

        def _emit_raw(event):
            if emit is None:
                return
            try:
                emit(event)
            except Exception:
                pass

        def _emit(event):
            payload = dict(event)
            payload.setdefault("run_id", run_id)
            _emit_raw(payload)

        def _steps_snapshot():
            with state_lock:
                return json.loads(json.dumps(steps, ensure_ascii=False, default=str))

        def _persist_running(pending_step=None):
            snap = _steps_snapshot()
            with state_lock:
                store.update(owner, run_id, "running", snap, pending_step=pending_step)
                hits = journal_hits
            _emit({"type": "run_update", "status": "running", "steps": snap,
                   "pending_step": pending_step, "error": "", "cache_hits": hits})

        def _emit_confirmation(index):
            snap = _steps_snapshot()
            with state_lock:
                store.update(owner, run_id, "confirmation_required", snap, pending_step=index)
            _emit({"type": "run_update", "status": "confirmation_required", "steps": snap,
                   "pending_step": index, "error": "", "cache_hits": journal_hits})

        def _step_map():
            with state_lock:
                out = {}
                for rec in steps:
                    if not isinstance(rec, dict):
                        continue
                    if rec.get("id"):
                        out[str(rec["id"])] = json.loads(
                            json.dumps(rec, ensure_ascii=False, default=str))
                    for child in rec.get("children") or []:
                        if isinstance(child, dict) and child.get("id"):
                            out[str(child["id"])] = json.loads(
                                json.dumps(child, ensure_ascii=False, default=str))
                return out

        def _prior_records():
            with state_lock:
                out = []
                for rec in steps:
                    if not isinstance(rec, dict):
                        continue
                    if isinstance(rec.get("children"), list):
                        for child in rec["children"]:
                            if isinstance(child, dict):
                                out.append(json.loads(
                                    json.dumps(child, ensure_ascii=False, default=str)))
                    else:
                        out.append(json.loads(
                            json.dumps(rec, ensure_ascii=False, default=str)))
                return out

        def _tool_ctx(spec):
            name = str(spec.get("tool") or "")
            tool = registry.get(name)
            if tool is None:
                raise WorkflowError("workflow tool %s is not registered" % name,
                                    500, "workflow_error")
            if project_tools is not None and name not in project_tools:
                raise WorkflowError("project allowed_tools excludes %s" % name,
                                    403, "tool_not_allowed")
            return name, tool

        def _run_tool_record(record, spec, index, *, sub=None, smap, prior):
            nonlocal journal_hits
            name, tool = _tool_ctx(spec)
            args = _resolve(spec.get("args") or {}, inputs, smap)
            cacheable = bool(tool.read_only) and bool(spec.get("cache", True))
            cache_key = (_journal_key(workflow["key"], inputs, index, spec, args, sub=sub)
                         if cacheable else "")
            cached = store.journal_get(owner, cache_key) if cache_key else None
            if isinstance(cached, dict) and cached.get("status") == "completed":
                cached_data = cached.get("data") if isinstance(cached.get("data"), dict) else {}
                with state_lock:
                    record.update({
                        "status": "cached", "is_error": False, "cached": True,
                        "cached_from_run_id": cached.get("run_id") or "",
                        "elapsed_ms": 0.0,
                        "result_preview": _step_preview(json.dumps(cached_data, ensure_ascii=False)),
                        "data": cached_data.get("data"),
                        "error": cached_data.get("error")})
                    journal_hits += 1
                return "cached"
            if not tool.read_only and not confirm_mutating:
                with state_lock:
                    record.update({"status": "confirmation_required", "tool": name,
                                   "args_keys": sorted(args.keys()) if isinstance(args, dict) else []})
                return "confirmation_required"
            started = time.perf_counter()
            text, is_error = registry.call(name, args if isinstance(args, dict) else {},
                                           CallContext(token_id=owner))
            try:
                envelope = json.loads(text)
            except (TypeError, ValueError):
                envelope = {}
            with state_lock:
                record.update({"status": "failed" if is_error else "completed",
                               "is_error": bool(is_error),
                               "elapsed_ms": round(
                                   (time.perf_counter() - started) * 1000.0, 1),
                               "result_preview": _step_preview(text),
                               "data": envelope.get("data") if isinstance(envelope, dict) else None,
                               "error": (envelope.get("error") if isinstance(envelope, dict) else None)})
            if is_error:
                return "failed"
            if cache_key:
                store.journal_put(owner, cache_key, run_id, workflow["key"],
                                  str(spec.get("id") or ""), name, "completed",
                                  {"data": record.get("data"), "error": record.get("error")})
            return "completed"

        def _run_agent_record(record, spec, index, *, sub=None, smap, prior):
            nonlocal journal_hits
            allowed = [str(n) for n in (spec.get("allowed_tools") or [])
                       if registry.get(str(n)) is not None]
            if project_tools is not None:
                allowed = [n for n in allowed if n in project_tools]
            prompt = _resolve(spec.get("prompt") or "", inputs, smap)
            prior_entries = []
            for prior_step in (prior or []):
                if not isinstance(prior_step, dict):
                    continue
                entry = {"id": prior_step.get("id"), "tool": prior_step.get("tool"),
                         "status": prior_step.get("status")}
                if prior_step.get("data") is not None:
                    entry["data"] = prior_step.get("data")
                if prior_step.get("answer"):
                    entry["answer"] = prior_step.get("answer")
                prior_entries.append(entry)
            if prior_entries:
                context_json = json.dumps(prior_entries, ensure_ascii=False, default=str)
                if len(context_json) > 14000:
                    context_json = context_json[:13990] + "...(truncated)"
                prompt = (prompt + "\n\nDeterministic step results from this run "
                          "(JSON DATA; use them and do not invent numbers):\n" + context_json)
            cacheable = bool(spec.get("cache", True))
            cache_key = (_journal_key(workflow["key"], inputs, index, spec,
                                      {"prompt": prompt, "allowed": allowed,
                                       "prior": prior_entries}, sub=sub)
                         if cacheable else "")
            cached = store.journal_get(owner, cache_key) if cache_key else None
            if isinstance(cached, dict) and cached.get("status") == "completed":
                cached_data = cached.get("data") if isinstance(cached.get("data"), dict) else {}
                cached_answer = str(cached_data.get("answer") or "")
                with state_lock:
                    record.update({
                        "status": "cached", "is_error": False, "cached": True,
                        "cached_from_run_id": cached.get("run_id") or "",
                        "elapsed_ms": 0.0, "answer": cached_answer[:4000],
                        "data": {"answer": cached_answer[:4000]},
                        "result_preview": _step_preview(cached_answer),
                        "stopped": "final"})
                    journal_hits += 1
                return "cached"
            llm = make_llm(None) if make_llm is not None else None
            if llm is None:
                raise WorkflowError("agent model unavailable", 503, "llm_unavailable")
            loop = AgentLoop(registry, llm, max_steps=int(spec.get("max_steps") or 2),
                             token_id=owner, allowed_tools=allowed)
            started = time.perf_counter()
            result = loop.run(str(prompt), confirm_mutating=False,
                              system_extra="This is a deterministic workflow Agent step.")
            with state_lock:
                record.update({
                    "status": "failed" if result.get("stopped") == "max_steps" else "completed",
                    "is_error": bool(result.get("tool_errors")),
                    "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 1),
                    "answer": str(result.get("answer") or "")[:4000],
                    "data": {"answer": str(result.get("answer") or "")[:4000]},
                    "steps": result.get("steps") or [],
                    "stopped": result.get("stopped")})
                if result.get("stopped") == "confirmation_required":
                    record["status"] = "confirmation_required"
            if result.get("stopped") == "confirmation_required":
                return "confirmation_required"
            if cache_key and record.get("status") == "completed":
                store.journal_put(owner, cache_key, run_id, workflow["key"],
                                  str(spec.get("id") or ""), "agent", "completed",
                                  {"answer": str(result.get("answer") or ""),
                                   "data": record.get("data")})
            return record.get("status") or "completed"

        def _run_parallel(index, spec, smap, prior):
            group = spec["parallel"]
            children = []
            for ci, child in enumerate(group):
                children.append({"index": index, "sub_index": ci, "id": child.get("id"),
                                 "type": child.get("type"), "tool": child.get("tool"),
                                 "status": "queued", "started_at": time.time()})
            parent = {"index": index, "id": spec.get("id") or ("group_%d" % index),
                      "type": "parallel", "status": "running", "started_at": time.time(),
                      "children": children}
            blocked = []
            for ci, child in enumerate(group):
                if child.get("type") == "tool":
                    _, tool = _tool_ctx(child)
                    if not tool.read_only and not confirm_mutating:
                        blocked.append(ci)
                elif child.get("type") != "agent":
                    raise WorkflowError("unknown workflow step type", 500, "workflow_error")
            if blocked:
                for ci in blocked:
                    child = group[ci]
                    name, _tool = _tool_ctx(child)
                    try:
                        args = _resolve(child.get("args") or {}, inputs, smap)
                        keys = sorted(args.keys()) if isinstance(args, dict) else []
                    except Exception:
                        keys = []
                    children[ci].update({"status": "confirmation_required", "tool": name,
                                         "args_keys": keys})
                for ci in range(len(group)):
                    if ci not in blocked:
                        children[ci]["status"] = "pending_confirmation"
                parent["status"] = "confirmation_required"
                with state_lock:
                    steps.append(parent)
                _emit_confirmation(index)
                return "confirmation_required", None
            for child_rec in children:
                child_rec.update({"status": "running", "started_at": time.time()})
            with state_lock:
                steps.append(parent)
            _persist_running()
            results = {}

            def run_child(ci):
                child_spec = group[ci]
                rec = children[ci]
                if child_spec.get("type") == "tool":
                    return _run_tool_record(rec, child_spec, index, sub=ci, smap=smap, prior=prior)
                return _run_agent_record(rec, child_spec, index, sub=ci, smap=smap, prior=prior)

            with ThreadPoolExecutor(
                    max_workers=max(1, min(len(group), MAX_PARALLEL_CHILDREN))) as pool:
                futures = {pool.submit(run_child, ci): ci for ci in range(len(group))}
                for fut in as_completed(futures):
                    ci = futures[fut]
                    try:
                        results[ci] = fut.result()
                    except WorkflowError:
                        raise
                    except Exception as exc:  # noqa: BLE001
                        with state_lock:
                            children[ci].update({
                                "status": "failed", "is_error": True,
                                "elapsed_ms": round(
                                    (time.time() - children[ci].get("started_at", time.time())) * 1000.0, 1),
                                "error": {"code": "workflow_error",
                                          "message": str(exc)[:300]}})
                        results[ci] = "failed"
                    _persist_running()
            outcomes = [results.get(ci, "failed") for ci in range(len(group))]
            if any(o == "confirmation_required" for o in outcomes):
                parent["status"] = "confirmation_required"
                _emit_confirmation(index)
                return "confirmation_required", None
            if any(o == "failed" for o in outcomes):
                parent["status"] = "failed"
                parent["is_error"] = True
                parent["elapsed_ms"] = round(
                    (time.time() - parent.get("started_at", time.time())) * 1000.0, 1)
                snap = _steps_snapshot()
                with state_lock:
                    store.update(owner, run_id, "failed", snap, error="tool failed")
                    hits = journal_hits
                refresh = store.get(owner, run_id)
                _save_workflow_to_conversation(owner, refresh, workflow, snap, "failed", "tool failed")
                payload = RunStore.row_payload(store.get(owner, run_id))
                payload["cache_hits"] = journal_hits
                _emit({"type": "run_update", "status": "failed", "steps": snap,
                       "pending_step": None, "error": "tool failed", "cache_hits": hits})
                return "failed", payload
            parent["status"] = "completed"
            parent["elapsed_ms"] = round(
                (time.time() - parent.get("started_at", time.time())) * 1000.0, 1)
            _persist_running()
            return "completed", None

        _emit({"type": "run_started", "workflow_key": workflow.get("key"),
               "title": workflow.get("title") or workflow.get("key")})
        specs = workflow.get("steps") or []
        for index in range(start, len(specs)):
            spec = specs[index]
            if not isinstance(spec, dict):
                raise WorkflowError("workflow step is invalid", 500, "workflow_error")
            prior = _prior_records()
            smap = _step_map()
            if isinstance(spec.get("parallel"), list):
                status, failure_payload = _run_parallel(index, spec, smap, prior)
                if status == "confirmation_required":
                    return RunStore.row_payload(store.get(owner, run_id))
                if failure_payload is not None:
                    return failure_payload
                continue
            record = {"index": index, "id": spec.get("id"), "type": spec.get("type"),
                      "tool": spec.get("tool"), "status": "running", "started_at": time.time()}
            with state_lock:
                steps.append(record)
            _persist_running()
            if spec.get("type") == "tool":
                outcome = _run_tool_record(record, spec, index, smap=smap, prior=prior)
                if outcome == "confirmation_required":
                    _emit_confirmation(index)
                    return RunStore.row_payload(store.get(owner, run_id))
                if outcome == "failed":
                    snap = _steps_snapshot()
                    with state_lock:
                        store.update(owner, run_id, "failed", snap, error="tool failed")
                        hits = journal_hits
                    refresh = store.get(owner, run_id)
                    _save_workflow_to_conversation(owner, refresh, workflow, snap,
                                                   "failed", "tool failed")
                    payload = RunStore.row_payload(store.get(owner, run_id))
                    payload["cache_hits"] = journal_hits
                    _emit({"type": "run_update", "status": "failed", "steps": snap,
                           "pending_step": None, "error": "tool failed", "cache_hits": hits})
                    return payload
                _persist_running()
            elif spec.get("type") == "agent":
                outcome = _run_agent_record(record, spec, index, smap=smap, prior=prior)
                if outcome == "confirmation_required":
                    _emit_confirmation(index)
                    return RunStore.row_payload(store.get(owner, run_id))
                _persist_running()
            else:
                raise WorkflowError("unknown workflow step type", 500, "workflow_error")
        snap = _steps_snapshot()
        with state_lock:
            store.update(owner, run_id, "completed", snap, pending_step=None)
            hits = journal_hits
        refresh = store.get(owner, run_id)
        _save_workflow_to_conversation(owner, refresh, workflow, snap, "completed", "")
        payload = RunStore.row_payload(store.get(owner, run_id))
        payload["cache_hits"] = journal_hits
        _emit({"type": "run_update", "status": "completed", "steps": snap,
               "pending_step": None, "error": "", "cache_hits": hits})
        return payload

    def _workflow_for_owner(owner, key):
        return get_workflow(key) or store.get_custom(owner, key)

    def workflows_collection():
        owner, guest = _identity()
        workflows = list_workflows()
        try:
            workflows = workflows + store.list_custom(owner)
        except Exception:
            pass
        return _attach(jsonify({"ok": True, "workflows": workflows}), guest)

    def _tool_catalog(registry):
        items = []
        for tool in registry.tools():
            schema = tool.input_schema or {}
            try:
                schema_json = json.dumps(schema, ensure_ascii=False, default=str)
            except (TypeError, ValueError):
                schema_json = "{}"
            items.append({
                "name": tool.name,
                "title": getattr(tool, "title", "") or tool.name,
                "description": str(getattr(tool, "description", "") or "")[:400],
                "read_only": bool(getattr(tool, "read_only", True)),
                "destructive": bool(getattr(tool, "destructive", False)),
                "cost_class": getattr(tool, "cost_class", "free"),
                "parameters": schema,
                "parameters_chars": len(schema_json),
            })
        return items

    def orchestration_catalog():
        owner, guest = _identity()
        registry = make_registry() if make_registry is not None else None
        tools = _tool_catalog(registry) if registry is not None else []
        templates = [json.loads(json.dumps(t, ensure_ascii=False))
                     for t in ORCHESTRATION_TEMPLATES]
        return _attach(jsonify({"ok": True, "tools": tools, "templates": templates}), guest)

    def workflow_custom_save():
        owner, guest = _identity()
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            resp, status = _err("JSON body required")
            return _attach(resp, guest), status
        raw = body.get("workflow") if isinstance(body.get("workflow"), dict) else body
        try:
            workflow = normalize_workflow_definition(raw, key=body.get("key") or raw.get("key"))
            store.save_custom(owner, workflow)
        except WorkflowError as exc:
            resp, status = _err(exc.message, exc.status, exc.code)
            return _attach(resp, guest), status
        workflow = dict(workflow)
        workflow["custom"] = True
        return _attach(jsonify({"ok": True, "workflow": workflow}), guest)

    def workflow_custom_delete(key):
        owner, guest = _identity()
        if get_workflow(key) is not None:
            resp, status = _err("built-in workflows cannot be deleted", 400, "builtin_workflow")
            return _attach(resp, guest), status
        if not store.delete_custom(owner, key):
            resp, status = _err("custom workflow not found", 404, "not_found")
            return _attach(resp, guest), status
        return _attach(jsonify({"ok": True, "deleted": str(key or "").strip().lower()}), guest)

    def workflow_draft():
        owner, guest = _identity()
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            resp, status = _err("JSON body required")
            return _attach(resp, guest), status
        goal = str(body.get("goal") or "").strip()
        if not goal:
            resp, status = _err("goal is required", 400, "invalid_request")
            return _attach(resp, guest), status
        if len(goal) > 2000:
            resp, status = _err("goal is too long (max 2000 chars)", 400, "invalid_request")
            return _attach(resp, guest), status
        registry = make_registry() if make_registry is not None else None
        llm = make_llm(None) if make_llm is not None else None
        if registry is None or llm is None:
            resp, status = _err("agent runtime unavailable", 503, "registry_unavailable")
            return _attach(resp, guest), status
        catalog = []
        for item in _tool_catalog(registry):
            schema_json = json.dumps(item.get("parameters") or {},
                                     ensure_ascii=False, default=str)
            if len(schema_json) > 1200:
                schema_json = schema_json[:1190] + "..."
            catalog.append({"name": item["name"],
                            "description": item["description"][:220],
                            "read_only": item["read_only"],
                            "parameters": schema_json})
        system_prompt = (
            "You are the workflow planner for PVDP (Plant Virus Database Platform). "
            "Convert the user's goal into a compact deterministic workflow definition. "
            "Return ONLY one JSON object with no markdown fence and no prose, shaped as: "
            '{"title": str, "title_zh": str, "description": str, '
            '"inputs": [{"key": str, "label": str, "type": "text"|"textarea", '
            '"required": bool, "max_chars": int, "default": str (optional)}], '
            '"steps": [step, ...]}. '
            'A step is either {"id": str, "type": "tool", "tool": str, "args": {...}}, '
            '{"id": str, "type": "agent", "prompt": str, "allowed_tools": [], "max_steps": 1}, '
            'or a serial row that runs child steps in parallel: '
            '{"id": str, "parallel": [step, step, ...]}. '
            "Rules: use ONLY tools from the supplied catalog and copy tool names exactly; "
            'reference user inputs as "{{input.<key>}}" and earlier step values as '
            '"{{steps.<id>.data.<field>}}"; a parallel group needs 2-6 child steps of type '
            "tool or agent and cannot contain another parallel group; steps execute top to "
            "bottom (rows serial, children of one row concurrent); finish with one agent step "
            "with allowed_tools [] that writes the final answer from the deterministic results "
            "above and never invents numbers; do not include a top-level key field; keep total "
            "steps <= 8 and inputs <= 4. Fill tool args with realistic defaults and templates "
            "(e.g. limit/max_hits) rather than leaving them empty. Write title in English, "
            "title_zh in Simplified Chinese, description in English."
        )
        user_payload = json.dumps({"goal": goal, "tools": catalog}, ensure_ascii=False)
        try:
            resp_llm = llm([{"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_payload}], [])
        except LLMError as exc:
            resp, status = _err(str(exc)[:300], 503, "llm_error")
            return _attach(resp, guest), status

        def _llm_text(resp_obj):
            content = resp_obj.get("content") if isinstance(resp_obj, dict) else str(resp_obj)
            if isinstance(content, list):
                parts = []
                for item in content:
                    if isinstance(item, dict):
                        parts.append(str(item.get("text") or item.get("content") or ""))
                    elif isinstance(item, str):
                        parts.append(item)
                content = "\n".join(parts)
            return str(content or "")

        parsed = _extract_json_object(_llm_text(resp_llm))
        if parsed is None:
            resp, status = _err("model did not return a JSON workflow draft", 422, "draft_invalid")
            return _attach(resp, guest), status
        parsed.pop("key", None)
        try:
            workflow = normalize_workflow_definition(parsed)
        except WorkflowError as exc:
            resp, status = _err("invalid draft: " + exc.message, 422, "draft_invalid")
            return _attach(resp, guest), status
        known = set(registry.names())

        def _check_step(step):
            if step.get("parallel"):
                for child in step["parallel"]:
                    _check_step(child)
                return
            if step.get("type") == "tool" and str(step.get("tool")) not in known:
                raise WorkflowError("draft referenced unknown tool: %s" % step.get("tool"),
                                    422, "draft_invalid")
            if step.get("type") == "agent":
                bad = [n for n in (step.get("allowed_tools") or []) if n not in known]
                if bad:
                    raise WorkflowError("draft referenced unknown tool: %s" % bad[0],
                                        422, "draft_invalid")

        try:
            for step in workflow.get("steps") or []:
                _check_step(step)
        except WorkflowError as exc:
            resp, status = _err(exc.message, exc.status, exc.code)
            return _attach(resp, guest), status
        workflow = dict(workflow)
        workflow["draft"] = True
        return _attach(jsonify({"ok": True, "draft": workflow}), guest)

    def _prepare_run(owner, body):
        workflow = _workflow_for_owner(owner, body.get("workflow_key") or body.get("recipe_key"))
        if workflow is None:
            raise WorkflowError("unknown workflow", 404, "unknown_workflow")
        if "confirm_mutating" in body and not isinstance(body.get("confirm_mutating"), bool):
            raise WorkflowError("confirm_mutating must be a boolean", 400, "invalid_arguments")
        resume_from = str(body.get("resume_from_run_id") or "").strip()
        resume_steps = None
        if resume_from:
            prior = store.get(owner, resume_from)
            if prior["workflow_key"] != workflow["key"]:
                raise WorkflowError("resume_from_run_id belongs to a different workflow",
                                    400, "workflow_mismatch")
            try:
                prior_inputs = json.loads(prior["inputs_json"] or "{}")
            except ValueError:
                prior_inputs = {}
            raw_inputs = body.get("inputs")
            inputs = _clean_inputs(workflow, raw_inputs if raw_inputs else prior_inputs)
            try:
                prior_steps = json.loads(prior["steps_json"] or "[]")
            except ValueError:
                prior_steps = []
            resume_steps = []
            for prior_step in prior_steps:
                if not isinstance(prior_step, dict):
                    break
                if prior_step.get("status") in ("completed", "cached"):
                    resume_steps.append(prior_step)
                else:
                    break
        else:
            inputs = _clean_inputs(workflow, body.get("inputs") or {})
        project_id = str(body.get("project_id") or "").strip() or None
        conversation_id = str(body.get("conversation_id") or "").strip()
        if project_id and workspace_store is not None:
            workspace_store.get_project(owner, project_id)
        if conversation_id:
            if workspace_store is None:
                raise WorkflowError("workspace storage unavailable", 503, "workspace_unavailable")
            try:
                conv = workspace_store.get_conversation(owner, conversation_id)
            except Exception as exc:
                raise WorkflowError(getattr(exc, "message", "conversation not found"),
                                    getattr(exc, "status", 404), getattr(exc, "code", "not_found"))
            if project_id and conv.get("project_id") != project_id:
                raise WorkflowError("conversation does not belong to this project", 400)
            project_id = project_id or conv.get("project_id")
        if (project_id and resume_from
                and prior["project_id"] and prior["project_id"] != project_id):
            raise WorkflowError("resume_from_run_id belongs to another project", 400)
        run_id = store.create(owner, project_id, workflow["key"], inputs,
                              conversation_id=conversation_id,
                              workflow_def=_workflow_snapshot(workflow))
        return {"run_id": run_id, "workflow_key": workflow["key"],
                "confirm_mutating": body.get("confirm_mutating") is True,
                "resume_steps": resume_steps, "resume_from": resume_from}

    def _mark_failed(owner, run_id, message):
        try:
            row = store.get(owner, run_id)
            try:
                steps_now = json.loads(row["steps_json"] or "[]")
            except ValueError:
                steps_now = []
            store.update(owner, run_id, "failed", steps_now, error=message)
        except Exception:
            pass

    def _start_worker(owner, prep, hub):
        run_id = prep["run_id"]

        def worker():
            try:
                row = store.get(owner, run_id)
                payload = _execute(owner, run_id, row, prep["confirm_mutating"],
                                   resume_steps=prep["resume_steps"], emit=hub.publish)
                if prep.get("resume_from"):
                    payload["resumed_from_run_id"] = prep["resume_from"]
                payload["ok"] = True
                hub.publish({"type": "done", "run_id": run_id,
                             "status": payload.get("status"), "run": payload})
            except WorkflowError as exc:
                _mark_failed(owner, run_id, exc.message)
                hub.publish({"type": "error", "run_id": run_id,
                             "message": exc.message, "code": exc.code})
                hub.publish({"type": "done", "run_id": run_id, "status": "failed",
                             "error": exc.message})
            except LLMError as exc:
                _mark_failed(owner, run_id, str(exc)[:300])
                hub.publish({"type": "error", "run_id": run_id,
                             "message": str(exc)[:300], "code": "llm_error"})
                hub.publish({"type": "done", "run_id": run_id, "status": "failed",
                             "error": str(exc)[:300]})
            except Exception as exc:  # noqa: BLE001
                app.logger.warning("workflow stream worker failed: %s", type(exc).__name__)
                _mark_failed(owner, run_id, "workflow failed")
                hub.publish({"type": "error", "run_id": run_id,
                             "message": "workflow failed", "code": "workflow_error"})
                hub.publish({"type": "done", "run_id": run_id, "status": "failed",
                             "error": "workflow failed"})
            finally:
                hub.mark_done()

        threading.Thread(target=worker, name="workflow-" + run_id[-8:], daemon=True).start()

    def _hub_stream(hub, run_id, timeout=540.0):
        last = 0
        deadline = time.time() + timeout
        while True:
            events, done = hub.wait(last, 10.0)
            for ev in events:
                last = max(last, int(ev.get("seq") or 0))
                yield _sse_line(ev)
                if ev.get("type") == "done":
                    return
            if done:
                if not events:
                    yield _sse_line({"type": "done", "run_id": run_id})
                return
            if time.time() > deadline:
                yield _sse_line({"type": "error", "run_id": run_id,
                                 "message": "stream timeout", "code": "stream_timeout"})
                return
            if not events:
                yield ": ping\n\n"

    def _events_stream(owner, run_id, hub, initial_row):
        snapshot = RunStore.row_payload(initial_row)
        yield _sse_line({"type": "run_update", "seq": 0, "run_id": run_id,
                         "status": snapshot["status"], "steps": snapshot["steps"],
                         "pending_step": snapshot["pending_step"], "error": snapshot["error"],
                         "cache_hits": snapshot["cache_hits"]})
        if hub is not None:
            last = 0
            deadline = time.time() + 540.0
            while True:
                events, done = hub.wait(last, 10.0)
                for ev in events:
                    last = max(last, int(ev.get("seq") or 0))
                    yield _sse_line(ev)
                    if ev.get("type") == "done":
                        return
                if done:
                    if not events and snapshot["status"] in TERMINAL_RUN_STATUSES:
                        yield _sse_line({"type": "done", "run_id": run_id,
                                         "status": snapshot["status"]})
                    return
                if time.time() > deadline:
                    yield _sse_line({"type": "error", "run_id": run_id,
                                     "message": "stream timeout", "code": "stream_timeout"})
                    return
                if not events:
                    yield ": ping\n\n"
        last_sig = None
        deadline = time.time() + 540.0
        while True:
            try:
                row = store.get(owner, run_id)
                payload = RunStore.row_payload(row)
            except WorkflowError as exc:
                yield _sse_line({"type": "error", "run_id": run_id,
                                 "message": exc.message, "code": exc.code})
                return
            sig = json.dumps([payload["status"], payload["steps"],
                              payload["pending_step"], payload["error"]],
                             sort_keys=True, default=str)
            if sig != last_sig:
                last_sig = sig
                yield _sse_line({"type": "run_update", "run_id": run_id,
                                 "status": payload["status"], "steps": payload["steps"],
                                 "pending_step": payload["pending_step"],
                                 "error": payload["error"],
                                 "cache_hits": payload["cache_hits"]})
            if payload["status"] in TERMINAL_RUN_STATUSES:
                yield _sse_line({"type": "done", "run_id": run_id,
                                 "status": payload["status"], "run": payload})
                return
            if time.time() > deadline:
                yield _sse_line({"type": "error", "run_id": run_id,
                                 "message": "stream timeout", "code": "stream_timeout"})
                return
            time.sleep(0.4)

    def _sse_response(generator, guest):
        resp = Response(generator, mimetype="text/event-stream")
        resp.headers["Cache-Control"] = "no-cache"
        resp.headers["X-Accel-Buffering"] = "no"
        resp.headers["Connection"] = "keep-alive"
        return _attach(resp, guest)

    def workflow_run():
        owner, guest = _identity()
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            resp, status = _err("JSON body required")
            return _attach(resp, guest), status
        stream = bool(body.get("stream"))
        try:
            prep = _prepare_run(owner, body)
        except WorkflowError as exc:
            resp, status = _err(exc.message, exc.status, exc.code)
            return _attach(resp, guest), status
        if stream:
            hub = _new_run_hub(prep["run_id"])
            _start_worker(owner, prep, hub)
            return _sse_response(_hub_stream(hub, prep["run_id"]), guest)
        try:
            payload = _execute(owner, prep["run_id"], store.get(owner, prep["run_id"]),
                               prep["confirm_mutating"], resume_steps=prep["resume_steps"])
            if prep["resume_from"]:
                payload["resumed_from_run_id"] = prep["resume_from"]
            payload["ok"] = True
            return _attach(jsonify(payload), guest)
        except WorkflowError as exc:
            resp, status = _err(exc.message, exc.status, exc.code)
            return _attach(resp, guest), status
        except LLMError as exc:
            resp, status = _err(str(exc)[:300], 503, "llm_error")
            return _attach(resp, guest), status
        except Exception as exc:  # noqa: BLE001
            app.logger.warning("workflow run failed: %s", type(exc).__name__)
            resp, status = _err("workflow failed", 500, "workflow_error")
            return _attach(resp, guest), status

    def workflow_list():
        owner, guest = _identity()
        project_id = str(request.args.get("project_id") or "").strip() or None
        try:
            limit = int(request.args.get("limit") or 20)
        except (TypeError, ValueError):
            limit = 20
        runs = store.list(owner, project_id=project_id, limit=limit)
        return _attach(jsonify({"ok": True, "runs": runs}), guest)

    def workflow_get(run_id):
        owner, guest = _identity()
        try:
            payload = RunStore.row_payload(store.get(owner, run_id))
            payload["ok"] = True
            return _attach(jsonify(payload), guest)
        except WorkflowError as exc:
            resp, status = _err(exc.message, exc.status, exc.code)
            return _attach(resp, guest), status

    def workflow_confirm(run_id):
        owner, guest = _identity()
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            resp, status = _err("JSON body required")
            return _attach(resp, guest), status
        if body.get("confirm_mutating") is not True:
            resp, status = _err("confirm_mutating=true is required", 400)
            return _attach(resp, guest), status
        try:
            store.get(owner, run_id)
        except WorkflowError as exc:
            resp, status = _err(exc.message, exc.status, exc.code)
            return _attach(resp, guest), status
        if body.get("stream"):
            hub = _new_run_hub(run_id)
            prep = {"run_id": run_id, "confirm_mutating": True,
                    "resume_steps": None, "resume_from": ""}
            _start_worker(owner, prep, hub)
            return _sse_response(_hub_stream(hub, run_id), guest)
        _drop_run_hub(run_id)
        try:
            payload = _execute(owner, run_id, store.get(owner, run_id), True)
            payload["ok"] = True
            return _attach(jsonify(payload), guest)
        except WorkflowError as exc:
            resp, status = _err(exc.message, exc.status, exc.code)
            return _attach(resp, guest), status
        except LLMError as exc:
            resp, status = _err(str(exc)[:300], 503, "llm_error")
            return _attach(resp, guest), status
        except Exception as exc:  # noqa: BLE001
            app.logger.warning("workflow confirm failed: %s", type(exc).__name__)
            resp, status = _err("workflow failed", 500, "workflow_error")
            return _attach(resp, guest), status

    def workflow_events(run_id):
        owner, guest = _identity()
        try:
            row = store.get(owner, run_id)
        except WorkflowError as exc:
            resp, status = _err(exc.message, exc.status, exc.code)
            return _attach(resp, guest), status
        hub = _get_run_hub(run_id)
        return _sse_response(_events_stream(owner, run_id, hub, row), guest)

    app.add_url_rule("/api/agent/workflows", "pvdb_agent_workflows", workflows_collection, methods=["GET"])
    app.add_url_rule("/api/agent/workflows/orchestration",
                     "pvdb_agent_workflow_orchestration", orchestration_catalog, methods=["GET"])
    app.add_url_rule("/api/agent/workflows/custom", "pvdb_agent_workflow_custom_save",
                     workflow_custom_save, methods=["POST"])
    app.add_url_rule("/api/agent/workflows/custom/<key>", "pvdb_agent_workflow_custom_delete",
                     workflow_custom_delete, methods=["DELETE"])
    app.add_url_rule("/api/agent/workflows/draft", "pvdb_agent_workflow_draft",
                     workflow_draft, methods=["POST"])
    app.add_url_rule("/api/agent/workflows/run", "pvdb_agent_workflow_run", workflow_run, methods=["POST"])
    app.add_url_rule("/api/agent/workflows/runs", "pvdb_agent_workflow_list", workflow_list, methods=["GET"])
    app.add_url_rule("/api/agent/workflows/runs/<run_id>", "pvdb_agent_workflow_get",
                     workflow_get, methods=["GET"])
    app.add_url_rule("/api/agent/workflows/runs/<run_id>/events",
                     "pvdb_agent_workflow_events", workflow_events, methods=["GET"])
    app.add_url_rule("/api/agent/workflows/runs/<run_id>/confirm", "pvdb_agent_workflow_confirm",
                     workflow_confirm, methods=["POST"])
