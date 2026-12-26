# -*- coding: utf-8 -*-
"""Egress and cost classification for PVDP agent tools.

Every tool in the shared registry carries:

* ``open_world`` – interacts with an external network/service or sends content
  to an LLM provider (drives the MCP ``openWorldHint`` annotation);
* ``cost_class`` – one of ``free`` (local data), ``network`` (external HTTP
  API), ``compute`` (submits or runs an async/expensive job) or ``model``
  (content sent to a model provider);
* ``egress`` – short human-readable destination shown on confirmation cards.

The classification lives here so it can be audited in one place and does not
drift when tools are added in ``pvdb_tools.py`` / ``pvdp_reference.py``.
"""
from __future__ import annotations

from typing import Dict

from .registry import ToolRegistry

# External scholarly / ontology APIs reached over HTTPS (read-only).
NETWORK_EGRESS: Dict[str, str] = {
    "pubmed_search": "PubMed E-utilities (NCBI, external HTTPS)",
    "pubmed_fetch": "PubMed E-utilities (NCBI, external HTTPS)",
    "europepmc_search": "Europe PMC API (external HTTPS)",
    "crossref_get_work": "Crossref API (external HTTPS)",
    "openalex_search_works": "OpenAlex API (external HTTPS)",
    "openalex_get_work": "OpenAlex API (external HTTPS)",
    "openalex_citations": "OpenAlex API (external HTTPS)",
    "openalex_references": "OpenAlex API (external HTTPS)",
    "openalex_search_authors": "OpenAlex API (external HTTPS)",
    "openalex_get_author": "OpenAlex API (external HTTPS)",
    "openalex_venue_info": "OpenAlex API (external HTTPS)",
    "arxiv_search": "arXiv API (external HTTPS)",
    "arxiv_get_papers": "arXiv API (external HTTPS)",
    "ols_terms": "EBI OLS API (external HTTPS)",
    "ols_ontologies": "EBI OLS API (external HTTPS)",
}

# Tools whose call sends the question/context to a model provider (directly or
# via the local RAG service, which calls DeepSeek).
MODEL_EGRESS: Dict[str, str] = {
    "knowledge_query": "local RAG service → DeepSeek model API (question leaves this host)",
}

# Side-effecting / job tools: local compute that may consume server resources.
COMPUTE_EGRESS: Dict[str, str] = {
    "design_primers": "local primer-design service (:5000)",
    "classify_contigs": "local Identify classification service (:5004)",
    "build_ncbi_submission": "local NCBI submission packaging service (:8170)",
    "submit_analysis": "local Analyze job service (queued job; result link returned)",
    "cancel_analysis": "local task store / Analyze job service",
    "submit_task": "local analysis task services (TaxaBLAST / Evolution / folding)",
    "reply_analysis": "local analysis task service",
    "local_browser_tool": "your browser (browser-local WASM workspace; no upload)",
    "similarity_search": "local TaxaBLAST service (queued similarity search)",
}

# Output preservation policy (see registry.OUTPUT_POLICIES).  Scientific,
# citation-bearing and structured results are exact: context compaction must
# not head/tail-prune or micro-stub them.  Raw sequence/artifact slices are
# passthrough: even the registry size-shaping guard leaves them untouched.
EXACT_OUTPUT_TOOLS = frozenset({
    "api_catalog", "dataset_query", "get_record", "fetch_document",
    "global_search", "resolve_virus_name", "virus_profile",
    "aggregate_dataset", "cohort_report", "knowledge_search",
    "literature_fulltext", "get_structures", "search_primers",
    "get_control_measures", "pvdp_dictionary", "pvdp_visual_evidence",
    "pvdp_dashboard", "suggest_names", "search_diseases",
    "list_analysis_tools", "get_analysis_status", "get_analysis_result",
    "get_analysis_events", "get_similarity_result", "note_search",
    "read_persisted_result",
})
PASSTHROUGH_OUTPUT_TOOLS = frozenset({
    "get_sequence", "read_persisted_result",
})


def apply_tool_policy(registry: ToolRegistry) -> ToolRegistry:
    """Attach egress/cost/output metadata to every registered tool (idempotent)."""
    for tool in registry.tools():
        if tool.name in PASSTHROUGH_OUTPUT_TOOLS:
            tool.output_policy = "passthrough"
        elif tool.name in EXACT_OUTPUT_TOOLS:
            tool.output_policy = "exact"
        if tool.name in NETWORK_EGRESS:
            tool.open_world = True
            tool.cost_class = "network"
            tool.egress = NETWORK_EGRESS[tool.name]
        elif tool.name in MODEL_EGRESS:
            tool.open_world = True
            tool.cost_class = "model"
            tool.egress = MODEL_EGRESS[tool.name]
        elif tool.name in COMPUTE_EGRESS:
            tool.cost_class = "compute"
            tool.egress = COMPUTE_EGRESS[tool.name]
        elif getattr(tool, "internal", False):
            tool.cost_class = tool.cost_class or "free"
            tool.egress = tool.egress or "owner-private local notes"
        elif not tool.read_only:
            # Any future side-effecting tool is classified conservatively.
            tool.cost_class = "compute"
            tool.egress = tool.egress or "local service"
    return registry


def tool_policy_summary(registry: ToolRegistry) -> Dict[str, int]:
    """Counts by cost class (useful for docs checks and observability tests)."""
    counts: Dict[str, int] = {}
    for tool in registry.tools():
        counts[tool.cost_class] = counts.get(tool.cost_class, 0) + 1
    return counts
