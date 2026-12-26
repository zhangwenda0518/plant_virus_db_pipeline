# -*- coding: utf-8 -*-
"""On-demand tool exposure (core tools resident, long-tail tools via tool_search).

Inspired by Alma's ToolSearch: only a small core tool set is sent to the model
on every step.  Long-tail tools are listed in a compact catalog and activated
by the read-only ``tool_search`` tool; the activated schemas are sent on the
next model step.  Activation is context management, not authorization: the
registry's server-side whitelist and ToolPipeline guards still apply.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence

from .registry import Tool, ToolRegistry

TOOL_SEARCH_NAME = "tool_search"

# Core tools always exposed to the in-product agent.  Everything else is
# discoverable through tool_search (and remains available to MCP callers via
# the full registry).
CORE_TOOL_NAMES = frozenset({
    "api_catalog", "dataset_query", "get_record", "fetch_document",
    "global_search", "resolve_virus_name", "virus_profile", "get_sequence",
    "aggregate_dataset", "cohort_report", "knowledge_search",
    "literature_fulltext", "get_structures", "search_primers",
    "get_control_measures", "read_persisted_result",
})
ALWAYS_EXPOSED_TOOL_NAMES = frozenset(CORE_TOOL_NAMES | {"load_skill"})
MAX_SEARCH_RESULTS = 6
MAX_CATALOG_LINE_CHARS = 180
MAX_CATALOG_CHARS = 8000


def _short_text(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[:max(1, limit - 1)].rstrip() + "…"


class ToolSearchState:
    """Per-turn exposure state shared by AgentLoop and the tool_search handler."""

    def __init__(self, registry: ToolRegistry, core_names: Sequence[str], *,
                 max_results: int = MAX_SEARCH_RESULTS):
        self.registry = registry
        self.max_results = max(1, min(12, int(max_results or MAX_SEARCH_RESULTS)))
        present = set(registry.names())
        self.exposed = {n for n in core_names if n in present}
        self.exposed.add(TOOL_SEARCH_NAME)
        self.activation_events: List[Dict[str, Any]] = []
        self._order = {n: i for i, n in enumerate(registry.names())}

    def hidden_names(self) -> List[str]:
        return [n for n in self.registry.names()
                if n not in self.exposed and n != TOOL_SEARCH_NAME]

    def active_specs(self) -> List[Dict[str, Any]]:
        return self.registry.openai_tools(names=self.exposed)

    def catalog_prompt(self) -> str:
        rows: List[str] = []
        for name in self.hidden_names():
            tool = self.registry.get(name)
            if tool is None:
                continue
            title = _short_text(tool.title or tool.description, 120)
            line = "  - %s: %s" % (name, title)
            if len(line) > MAX_CATALOG_LINE_CHARS:
                line = line[:MAX_CATALOG_LINE_CHARS - 1].rstrip() + "…"
            rows.append(line)
        if not rows:
            return ""
        header = (
            "## Long-tail TOOL CATALOG — activate with the `%s` tool\n"
            "Only core tools are loaded in this turn. Installed tools not listed above stay "
            "unloaded to save context. When a task needs one of them, call `%s` with a short "
            "name/action/dataset query; matching tools are activated with their input schemas "
            "and become callable on the next step. If a tool is already available above, call "
            "it directly instead of searching again.\n"
            % (TOOL_SEARCH_NAME, TOOL_SEARCH_NAME)
        )
        text = header + "\n".join(rows)
        if len(text) > MAX_CATALOG_CHARS:
            text = text[:MAX_CATALOG_CHARS - 1].rstrip() + "\n…"
        return text

    def search(self, query: str, limit: Optional[int] = None) -> Dict[str, Any]:
        raw_query = " ".join(str(query or "").split())[:300]
        terms = [t for t in re.split(r"[^A-Za-z0-9_\u4e00-\u9fff.-]+", raw_query.lower()) if t]
        if not terms:
            return {
                "query": raw_query, "activated": [], "already_exposed": [],
                "hidden_remaining": len(self.hidden_names()),
                "note": "Provide a tool name, action, dataset or keyword to search.",
            }
        candidates: List[tuple] = []
        for name in self.registry.names():
            if name == TOOL_SEARCH_NAME:
                continue
            tool = self.registry.get(name)
            if tool is None:
                continue
            name_low = name.lower()
            title_low = str(tool.title or "").lower()
            desc_low = str(tool.description or "").lower()
            score = 0
            phrase = raw_query.lower()
            if phrase == name_low:
                score += 120
            elif phrase and phrase in name_low:
                score += 50
            for term in terms:
                if term == name_low:
                    score += 40
                elif term in name_low:
                    score += 18
                if term in title_low:
                    score += 10
                if term in desc_low:
                    score += 4
            if score <= 0:
                continue
            already = name in self.exposed
            candidates.append((score, 0 if already else 1,
                               self._order.get(name, 999), name, already, tool))
        candidates.sort(key=lambda item: (-item[0], item[1], item[2], item[3]))
        take = max(1, min(self.max_results, int(limit or self.max_results)))
        selected = candidates[:take]
        activated: List[Dict[str, Any]] = []
        already_exposed: List[str] = []
        newly: List[str] = []
        for _score, _fresh, _order, name, already, tool in selected:
            if already:
                already_exposed.append(name)
                continue
            self.exposed.add(name)
            newly.append(name)
            activated.append({
                "name": name,
                "title": tool.title,
                "description": _short_text(tool.description, 500),
                "input_schema": tool.input_schema,
            })
        if newly:
            self.activation_events.append({"query": raw_query, "tools": newly})
        remaining = len(self.hidden_names())
        if activated:
            note = ("Activated %d tool(s); their input schemas are included below and they "
                    "are callable on the next step." % len(activated))
        elif already_exposed:
            note = "Matching tool(s) are already exposed; call them directly."
        else:
            note = ("No long-tail tool matched. Try a shorter keyword such as a tool name, "
                    "action, dataset or organism term.")
        return {
            "query": raw_query,
            "activated": activated,
            "already_exposed": already_exposed,
            "hidden_remaining": remaining,
            "note": note,
        }


def attach_tool_search(registry: ToolRegistry,
                       *, core_names: Optional[Sequence[str]] = None,
                       max_results: int = MAX_SEARCH_RESULTS) -> tuple:
    """Attach the read-only ``tool_search`` tool to a cloned registry.

    Returns ``(registry, state)``.  When the registry has no known core tools
    (small custom registries in tests) or no hidden tools, nothing is changed
    and state is None so all tools stay exposed.
    """
    if registry.get(TOOL_SEARCH_NAME) is not None:
        return registry, None
    base_core = set(CORE_TOOL_NAMES if core_names is None else core_names)
    present_core = [n for n in registry.names() if n in base_core]
    if not present_core:
        return registry, None
    seed = list(present_core)
    for name in registry.names():
        if name in ALWAYS_EXPOSED_TOOL_NAMES and name not in seed:
            seed.append(name)
    state = ToolSearchState(registry, seed, max_results=max_results)
    if not state.hidden_names():
        return registry, None

    def _handler(args: Dict[str, Any], _ctx: Any) -> Dict[str, Any]:
        limit = args.get("limit")
        try:
            limit_int = int(limit) if limit is not None else None
        except (TypeError, ValueError):
            limit_int = None
        return state.search(str(args.get("query") or ""), limit=limit_int)

    registry.register(Tool(
        name=TOOL_SEARCH_NAME,
        title="Search and activate long-tail tools",
        description=(
            "Search the long-tail PVDP tool catalog and activate matching tools. "
            "Only core tools are loaded initially; call this when the user's task needs a "
            "tool not already available in this turn (e.g. SRA, Serratus, analysis jobs, "
            "literature APIs, notes, structure tools). Returns matching tool names, "
            "descriptions and input schemas; activated tools become callable on the next step. "
            "Do not call it for tools already available."),
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "minLength": 1, "maxLength": 300,
                          "description": "Tool name, action, dataset or keyword"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 8,
                          "description": "Maximum matches to activate (default 5)"},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        handler=_handler,
        read_only=True, idempotent=True, destructive=False, open_world=False,
        cost_class="free", help_url="/help/mcp.html#tools",
        output_policy="exact",
    ))
    return registry, state
