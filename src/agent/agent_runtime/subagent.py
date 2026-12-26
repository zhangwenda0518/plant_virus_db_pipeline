# -*- coding: utf-8 -*-
"""Read-only role subagents for the PVDP agent.

The main agent can delegate a focused question to a restricted child
``AgentLoop`` that can only call read-only tools for a role:

- ``literature_review`` (tool ``literature_subagent``): literature/knowledge synthesis.
- ``data_analysis`` (tool ``data_subagent``): exact dataset counts, filters and records.
- ``sequence_analysis`` (tool ``analysis_subagent``): sequence/task/analysis read-only checks.

Each child has its own context window, returns a structured answer plus
citations/steps, and never performs mutations (restricted to read-only names
and run through ``ToolPipeline`` with mutating tools absent).
"""
from __future__ import annotations

import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional

from .envelope import ToolError
from .registry import Tool, ToolRegistry

LITERATURE_SUBAGENT_TOOLS = [
    "resolve_virus_name", "virus_profile", "dataset_query", "aggregate_dataset",
    "get_record", "global_search", "knowledge_query", "knowledge_search",
    "literature_fulltext", "search_diseases", "get_control_measures",
    "get_molecular_phylogeny", "pubmed_search", "pubmed_fetch",
    "europepmc_search", "crossref_get_work", "openalex_search_works",
    "openalex_get_work", "openalex_citations", "openalex_references",
    "arxiv_search", "arxiv_get_papers", "suggest_names",
]

DATA_SUBAGENT_TOOLS = [
    "api_catalog", "dataset_query", "get_record", "aggregate_dataset",
    "cohort_report", "resolve_virus_name", "virus_profile", "get_sequence",
    "sequence_stats", "seqkit_stats", "seqkit_validate", "seqkit_file_info",
    "seqkit_report", "knowledge_search", "literature_fulltext",
    "pvdp_dictionary", "pvdp_output_guide",
]

ANALYSIS_SUBAGENT_TOOLS = [
    "resolve_virus_name", "virus_profile", "get_sequence", "sequence_stats",
    "get_similarity_result", "search_primers", "get_structures",
    "get_molecular_phylogeny", "docking_catalog", "sra_query", "serratus_query",
    "serratus_sequence", "seqkit_stats", "seqkit_validate", "seqkit_file_info",
    "seqkit_report", "list_analysis_tools", "plan_local_analysis",
    "get_analysis_status", "get_analysis_result", "list_analyses",
    "pvdp_dictionary", "knowledge_search",
]

SUBAGENT_PROMPT = """You are the PVDP read-only literature/review subagent.
Your job is to gather and synthesize evidence for one focused plant-virus
literature or review question. Rules:
- Use only the provided read-only PVDP literature/knowledge/database tools.
- Prefer local curated records and RAG evidence; use external literature only
  when local evidence is missing or the user explicitly needs updates.
- Cite returned citations as [n]; distinguish curated records, full-text
  extracts, abstracts and literature mentions. Never invent papers or findings.
- State the evidence basis (local database / local knowledge base / external
  literature / general knowledge) and material limitations.
- Return a concise answer focused on the requested question; do not call
  mutating tools and do not claim a job/file exists unless a tool returned it.
- Answer in the same language as the question."""

DATA_SUBAGENT_PROMPT = """You are the PVDP read-only data subagent.
Your job is to answer one focused dataset/count/record question with exact,
reproducible numbers. Rules:
- Use only the provided read-only PVDP data/sequence/dictionary tools.
- Every number must come from a tool result; state the dataset, filters,
  denominator, n and returned record IDs/fields. Never estimate counts.
- Prefer aggregate_dataset/dataset_query for counts and get_record for details;
  use cohort_report only when asked for a multi-dataset overview.
- If a filter is ambiguous, say which field/value you used and what the
  unfiltered baseline was when available.
- Never claim mutations, jobs, files or downloads; use readonly tools only.
- Cite returned identifiers (accessions, species names, dataset names) and
  mention material scope limits. Answer in the same language as the question."""

ANALYSIS_SUBAGENT_PROMPT = """You are the PVDP read-only sequence/analysis subagent.
Your job is to answer one focused question about sequences, structures,
primers, surveillance records or an existing analysis task. Rules:
- Use only the provided read-only sequence/analysis/database tools.
- Report statuses, lengths, counts and identifiers exactly as returned by tools;
  never infer a job is finished or a file exists unless a tool says so.
- For task checks, call get_analysis_status/get_analysis_result with the exact
  task_id; for sequences use get_sequence/sequence_stats only on returned accessions.
- Distinguish curated records from predictions and state material scope limits.
- Do not submit, cancel or retry tasks; read-only only. Answer in the same
  language as the question."""


SUBAGENT_ROLES: Dict[str, Dict[str, Any]] = {
    "literature_review": {
        "tool_name": "literature_subagent",
        "title": "Literature/review subagent",
        "description": (
            "Delegate a focused plant-virus literature or review question to a read-only "
            "subagent that searches PVDP knowledge/literature tools and returns a cited "
            "synthesis. Use for multi-paper synthesis, evidence summaries or review-style "
            "questions; do not use for simple single-record lookups."),
        "prompt": SUBAGENT_PROMPT,
        "tools": LITERATURE_SUBAGENT_TOOLS,
    },
    "data_analysis": {
        "tool_name": "data_subagent",
        "title": "Data/statistics subagent",
        "description": (
            "Delegate a focused dataset/count/record question to a read-only data subagent "
            "that computes exact filtered counts, records and denominators through PVDP data "
            "tools. Use for dataset comparisons, cohort counts or multi-filter breakdowns; "
            "returns a concise result with dataset/filter/denominator notes."),
        "prompt": DATA_SUBAGENT_PROMPT,
        "tools": DATA_SUBAGENT_TOOLS,
    },
    "sequence_analysis": {
        "tool_name": "analysis_subagent",
        "title": "Sequence/analysis subagent",
        "description": (
            "Delegate a focused read-only question about sequences, structures, primers, "
            "surveillance records or an existing analysis task to a read-only analysis "
            "subagent. It checks exact task/sequence/record evidence and returns a concise "
            "answer; it cannot submit, cancel or retry jobs."),
        "prompt": ANALYSIS_SUBAGENT_PROMPT,
        "tools": ANALYSIS_SUBAGENT_TOOLS,
    },
}
SUBAGENT_TOOL_NAMES = tuple(meta["tool_name"] for meta in SUBAGENT_ROLES.values())


def _subagent_registry(registry: ToolRegistry, allowed_tools: Optional[List[str]] = None,
                       tool_names: Optional[List[str]] = None) -> ToolRegistry:
    pool = tool_names if tool_names is not None else LITERATURE_SUBAGENT_TOOLS
    names = [n for n in pool if registry.get(n) is not None]
    if allowed_tools is not None:
        allowed = set(allowed_tools)
        names = [n for n in names if n in allowed]
    # Defense in depth: only read-only, non-destructive tools reach a child loop.
    safe = []
    for name in names:
        tool = registry.get(name)
        if tool is not None and tool.read_only and not tool.destructive:
            safe.append(name)
    return registry.restricted(safe)


def run_role_subagent(role: str, question: str, *, llm: Any, registry: ToolRegistry,
                      allowed_tools: Optional[List[str]] = None,
                      history: Optional[List[Dict[str, Any]]] = None,
                      history_summary: str = "",
                      max_steps: int = 6,
                      timeout: float = 90.0,
                      deadline: Optional[float] = None,
                      cancel_event: Optional[Any] = None,
                      token_id: str = "",
                      snapshot: Optional[str] = None) -> Dict[str, Any]:
    """Run a read-only child AgentLoop for any configured role."""
    from .agent_loop import AgentLoop  # local import avoids a module cycle

    meta = SUBAGENT_ROLES.get(str(role))
    if meta is None:
        raise ToolError("invalid_arguments", "unknown subagent role %r" % role)
    question = str(question or "").strip()
    if not question:
        raise ToolError("invalid_arguments", meta["tool_name"] + " query is required")
    sub_registry = _subagent_registry(registry, allowed_tools, tool_names=meta["tools"])
    if not sub_registry.names():
        raise ToolError("subagent_unavailable", "no read-only %s tools are available" % role)
    child_deadline = time.time() + max(5.0, float(timeout or 90.0))
    if deadline is not None:
        child_deadline = min(child_deadline, float(deadline))
    trace_id = uuid.uuid4().hex[:20]
    loop = AgentLoop(sub_registry, llm, max_steps=max(1, min(10, int(max_steps))),
                     token_id=token_id or (role + "-subagent"), snapshot=snapshot)
    result = loop.run(
        question, history=history or [], history_summary=history_summary,
        system_extra=meta["prompt"], enable_revision=False,
        enable_verification=True, deadline=child_deadline,
        cancel_event=cancel_event, trace_id=trace_id,
    )
    steps = []
    for step in result.get("steps") or []:
        if isinstance(step, dict):
            steps.append({
                "step": step.get("step"), "tool": step.get("tool"),
                "is_error": bool(step.get("is_error")),
                "result_preview": str(step.get("result_preview") or "")[:240],
            })
    return {
        "subagent": role,
        "answer": result.get("answer") or "",
        "citations": result.get("citations") or [],
        "steps": steps,
        "verification": result.get("verification") or {},
        "trace_id": result.get("trace_id") or trace_id,
        "answer_status": result.get("answer_status") or "",
        "read_only": True,
        "tools_available": sub_registry.names(),
    }


def run_literature_subagent(question: str, *, llm: Any, registry: ToolRegistry,
                            allowed_tools: Optional[List[str]] = None,
                            history: Optional[List[Dict[str, Any]]] = None,
                            history_summary: str = "",
                            max_steps: int = 6,
                            timeout: float = 90.0,
                            deadline: Optional[float] = None,
                            cancel_event: Optional[Any] = None,
                            token_id: str = "",
                            snapshot: Optional[str] = None) -> Dict[str, Any]:
    """Run the read-only literature child AgentLoop (backward-compatible wrapper)."""
    return run_role_subagent(
        "literature_review", question, llm=llm, registry=registry,
        allowed_tools=allowed_tools, history=history, history_summary=history_summary,
        max_steps=max_steps, timeout=timeout, deadline=deadline,
        cancel_event=cancel_event, token_id=token_id or "literature-subagent",
        snapshot=snapshot)


def run_data_subagent(question: str, **kwargs: Any) -> Dict[str, Any]:
    return run_role_subagent("data_analysis", question, **kwargs)


def run_analysis_subagent(question: str, **kwargs: Any) -> Dict[str, Any]:
    return run_role_subagent("sequence_analysis", question, **kwargs)


PARALLEL_RESEARCH_ROLES = ("literature_review", "data_analysis", "sequence_analysis")


def run_parallel_research(question: str, *, llm: Any, registry: ToolRegistry,
                          roles: Optional[List[str]] = None,
                          allowed_tools: Optional[List[str]] = None,
                          max_steps: int = 6, timeout: float = 90.0,
                          deadline: Optional[float] = None,
                          cancel_event: Optional[Any] = None,
                          token_id: str = "",
                          snapshot: Optional[str] = None) -> Dict[str, Any]:
    """Run read-only role subagents concurrently and aggregate their outputs."""
    query = str(question or "").strip()
    if not query:
        raise ToolError("invalid_arguments", "query is required")
    requested = [str(r).strip() for r in (roles or PARALLEL_RESEARCH_ROLES)]
    wanted = []
    for role in requested:
        if role in SUBAGENT_ROLES and role not in wanted:
            wanted.append(role)
    if not wanted:
        raise ToolError("invalid_arguments",
                        "roles must include literature_review, data_analysis or sequence_analysis")
    available = []
    for role in wanted:
        meta = SUBAGENT_ROLES[role]
        if any(registry.get(n) is not None for n in meta["tools"]):
            available.append(role)
    if not available:
        raise ToolError("subagent_unavailable", "no read-only subagent tools are available")

    started = time.time()
    results: Dict[str, Dict[str, Any]] = {}
    errors: Dict[str, Dict[str, Any]] = {}

    def _worker(role: str):
        return role, run_role_subagent(
            role, query, llm=llm, registry=registry, allowed_tools=allowed_tools,
            max_steps=max_steps, timeout=timeout, deadline=deadline,
            cancel_event=cancel_event,
            token_id=token_id or ("parallel-" + role), snapshot=snapshot)

    with ThreadPoolExecutor(max_workers=max(1, min(3, len(available)))) as pool:
        futures = {pool.submit(_worker, role): role for role in available}
        for fut in as_completed(futures):
            role = futures[fut]
            try:
                _, res = fut.result()
                results[role] = res
            except Exception as exc:  # noqa: BLE001
                errors[role] = {"error": str(exc)[:300], "type": type(exc).__name__}

    subagents = []
    citations = []
    seen = set()
    for role in available:
        res = results.get(role)
        if not isinstance(res, dict):
            continue
        sub = {
            "role": role,
            "answer": str(res.get("answer") or ""),
            "answer_status": res.get("answer_status") or "",
            "verification": res.get("verification") or {},
            "citations": res.get("citations") or [],
            "steps": res.get("steps") or [],
            "trace_id": res.get("trace_id") or "",
        }
        subagents.append(sub)
        for cite in sub["citations"]:
            if not isinstance(cite, dict):
                continue
            item = dict(cite)
            item.setdefault("subagent", role)
            key = (item.get("source"), item.get("title"),
                   item.get("doi") or item.get("pmid") or "", item.get("url"))
            if key in seen:
                continue
            seen.add(key)
            citations.append(item)

    statuses = [(results[r].get("verification") or {}).get("status")
                for r in results if isinstance(results.get(r), dict)]
    if any(s == "failed" for s in statuses):
        vstatus = "failed"
    elif any(s == "warning" for s in statuses):
        vstatus = "warning"
    elif any(s == "passed" for s in statuses):
        vstatus = "passed"
    else:
        vstatus = "not_applicable"
    if vstatus == "passed":
        answer_status = "verified"
    elif vstatus == "warning":
        answer_status = "warning"
    else:
        answer_status = "unverified"
    preview = "\n\n".join("%s: %s" % (s["role"], s["answer"][:900])
                            for s in subagents if s.get("answer"))[:4000]
    return {
        "subagent": "parallel_research",
        "question": query,
        "roles_run": [s["role"] for s in subagents],
        "subagents": subagents,
        "errors": [dict(role=r, **info) for r, info in errors.items()],
        "citations": citations[:40],
        "aggregate_preview": preview,
        "verification": {"status": vstatus},
        "answer_status": answer_status,
        "elapsed_ms": round((time.time() - started) * 1000.0, 1),
        "read_only": True,
    }


def _attach_parallel_research_tool(registry: ToolRegistry, llm: Any, *,
                                   allowed_tools: Optional[List[str]] = None,
                                   token_id: str = "",
                                   snapshot: Optional[str] = None,
                                   enabled: bool = True) -> ToolRegistry:
    tool_name = "parallel_research"
    if not enabled or llm is None or registry.get(tool_name) is not None:
        return registry
    if allowed_tools is not None and tool_name not in allowed_tools:
        return registry
    if not any(any(registry.get(n) is not None for n in SUBAGENT_ROLES[r]["tools"])
               for r in PARALLEL_RESEARCH_ROLES):
        return registry

    def _handler(args: Dict[str, Any], ctx: Any) -> Dict[str, Any]:
        query = str((args or {}).get("query") or "").strip()
        if not query:
            raise ToolError("invalid_arguments", "query is required")
        focus = str((args or {}).get("focus") or "").strip()
        prompt = query + (("\nFocus: " + focus) if focus else "")
        extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
        return run_parallel_research(
            prompt, llm=llm, registry=registry, roles=args.get("roles"),
            allowed_tools=allowed_tools, token_id=token_id, snapshot=snapshot,
            deadline=extra.get("deadline"), cancel_event=extra.get("cancel_event"))

    registry.register(Tool(
        name=tool_name,
        title="Parallel multi-agent research",
        description=(
            "Run read-only role subagents (literature_review, data_analysis, sequence_analysis) "
            "IN PARALLEL on one question, then aggregate their answers, citations and verification. "
            "Use once for complex multi-hop questions that need both database counts and literature/"
            "knowledge evidence, instead of calling individual subagent tools sequentially."),
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Question or research task for all subagents."},
                "roles": {"type": "array", "maxItems": 3,
                          "items": {"type": "string",
                                    "enum": ["literature_review", "data_analysis", "sequence_analysis"]},
                          "description": "Optional subset of roles; defaults to all three."},
                "focus": {"type": "string", "description": "Optional emphasis or constraints."},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        handler=_handler,
        read_only=True,
        idempotent=True,
        cost_class="model",
        egress="LLM provider (parallel subagents)",
        timeout_ms=120000,
    ))
    return registry


def _attach_role_tool(registry: ToolRegistry, llm: Any, role: str, *,
                      allowed_tools: Optional[List[str]] = None,
                      token_id: str = "",
                      snapshot: Optional[str] = None,
                      enabled: bool = True) -> ToolRegistry:
    meta = SUBAGENT_ROLES[role]
    tool_name = meta["tool_name"]
    if not enabled or llm is None or registry.get(tool_name) is not None:
        return registry
    if allowed_tools is not None and tool_name not in allowed_tools:
        return registry
    if not any(registry.get(n) is not None for n in meta["tools"]):
        return registry

    def _handler(args: Dict[str, Any], ctx: Any) -> Dict[str, Any]:
        query = str((args or {}).get("query") or "").strip()
        focus = str((args or {}).get("focus") or "").strip()
        if not query:
            raise ToolError("invalid_arguments", "query is required")
        prompt = query + (("\nFocus: " + focus) if focus else "")
        extra = ctx.extra if isinstance(getattr(ctx, "extra", None), dict) else {}
        child = run_role_subagent(
            role, prompt, llm=llm, registry=registry, allowed_tools=allowed_tools,
            token_id=token_id, snapshot=snapshot,
            deadline=extra.get("deadline"), cancel_event=extra.get("cancel_event"),
        )
        return {
            "subagent": child["subagent"],
            "answer": child.get("answer") or "",
            "citations": child.get("citations") or [],
            "steps": child.get("steps") or [],
            "verification": child.get("verification") or {},
            "trace_id": child.get("trace_id") or "",
            "answer_status": child.get("answer_status") or "",
            "read_only": True,
        }

    registry.register(Tool(
        name=tool_name,
        title=meta["title"],
        description=meta["description"],
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Focused question for the subagent."},
                "focus": {"type": "string", "description": "Optional emphasis or constraint."},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        handler=_handler,
        read_only=True,
        idempotent=True,
        cost_class="model",
        egress="LLM provider (subagent)",
    ))
    return registry


def attach_literature_subagent(registry: ToolRegistry, llm: Any, *,
                               allowed_tools: Optional[List[str]] = None,
                               token_id: str = "",
                               snapshot: Optional[str] = None,
                               enabled: bool = True) -> ToolRegistry:
    """Register the ``literature_subagent`` tool on a per-request registry."""
    return _attach_role_tool(registry, llm, "literature_review",
                             allowed_tools=allowed_tools, token_id=token_id,
                             snapshot=snapshot, enabled=enabled)


def attach_data_subagent(registry: ToolRegistry, llm: Any, *,
                         allowed_tools: Optional[List[str]] = None,
                         token_id: str = "",
                         snapshot: Optional[str] = None,
                         enabled: bool = True) -> ToolRegistry:
    return _attach_role_tool(registry, llm, "data_analysis",
                             allowed_tools=allowed_tools, token_id=token_id,
                             snapshot=snapshot, enabled=enabled)


def attach_analysis_subagent(registry: ToolRegistry, llm: Any, *,
                             allowed_tools: Optional[List[str]] = None,
                             token_id: str = "",
                             snapshot: Optional[str] = None,
                             enabled: bool = True) -> ToolRegistry:
    return _attach_role_tool(registry, llm, "sequence_analysis",
                             allowed_tools=allowed_tools, token_id=token_id,
                             snapshot=snapshot, enabled=enabled)


def attach_subagents(registry: ToolRegistry, llm: Any, *,
                     allowed_tools: Optional[List[str]] = None,
                     token_id: str = "",
                     snapshot: Optional[str] = None,
                     enabled: bool = True) -> ToolRegistry:
    """Register all configured read-only role subagents (one per role)."""
    for role in SUBAGENT_ROLES:
        _attach_role_tool(registry, llm, role, allowed_tools=allowed_tools,
                          token_id=token_id, snapshot=snapshot, enabled=enabled)
    _attach_parallel_research_tool(registry, llm, allowed_tools=allowed_tools,
                                   token_id=token_id, snapshot=snapshot, enabled=enabled)
    return registry
