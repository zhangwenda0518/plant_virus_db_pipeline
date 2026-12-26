# -*- coding: utf-8 -*-
"""Deterministic post-answer verification for the PVDP agent.

Inspired by CASPA's completeness guards, raw-evidence checks and independent
cross-validation layer.  The verifier never calls an LLM: it only compares the
final answer with the tool results and request actually observed in the turn.

Checks are deliberately conservative:
* explicit request entities (accessions, compared viruses) must be covered;
* DOI/PMID citations must appear in this turn's tool results, and identifiers
  sourced only from external literature tools must be labelled as external;
* count-like claims must appear somewhere in the returned evidence;
* host-count, vector-evidence and nonvector-polarity caveats are checked;
* workflow contracts add fixed-stage checks for briefs, comparisons, primer
  design and analysis plans;
* unverifiable claims are returned in ``unverified_claims`` and actionable gaps
  in ``evidence_requests`` for one bounded revision pass or UI display.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .contracts import evaluate_contracts
from .claims import evaluate_claims, summarize_claims, _arithmetic_verified_numbers
from .conflicts import detect_conflicts, summarize_conflicts

ACCESSION_RE = re.compile(r"\b[A-Z]{1,4}_?\d{5,}\.\d{1,2}\b")
DOI_RE = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+\b", re.IGNORECASE)
PMID_RE = re.compile(r"\bPMID\s*[:：]?\s*(\d{1,9})\b", re.IGNORECASE)
COUNT_CLAIM_RE = re.compile(
    r"(?<![\w.])(\d[\d,]{0,11})\s*"
    r"(records?|rows?|entries|hosts?|species|pairs?|triplets?|条|个|种|对|份|例|株)",
    re.IGNORECASE,
)
COMPARE_RE = re.compile(r"\b(?:compare|comparison|versus|vs\.?|differences?)\b|比较|对比|差异", re.IGNORECASE)
HOST_Q_RE = re.compile(r"\b(?:hosts?|host range|hosts? and)\b|宿主|寄主|寄主范围", re.IGNORECASE)
VECTOR_Q_RE = re.compile(r"\b(?:vectors?|transmission|transmit|transmitted)\b|媒介|传播|传毒", re.IGNORECASE)
EXTERNAL_TOOL_PREFIXES = ("pubmed_", "openalex_", "crossref_", "europepmc_", "arxiv_", "ols_")
LOCAL_LITERATURE_DATASETS = ("literature.papers", "literature.curated")
KNOWLEDGE_TOOLS = ("knowledge_query", "knowledge_search", "literature_fulltext")
EXTERNAL_LABEL_RE = re.compile(
    r"\b(?:external|PubMed|OpenAlex|Crossref|Europe\s*PMC|EuropePMC|arXiv)\b|外部",
    re.IGNORECASE,
)
GENERAL_KNOWLEDGE_RE = re.compile(
    r"\b(?:general\s+knowledge|model\s+knowledge|not\s+platform\s+records?)\b|"
    r"一般知识|模型通识|通用知识|不是平台记录|非平台记录",
    re.IGNORECASE,
)
LOCAL_GAP_RE = re.compile(
    r"\b(?:not\s+found\s+in\s+the\s+local|not\s+in\s+the\s+local|knowledge\s+base\s+did\s+not|"
    r"no\s+(?:local\s+)?record|local\s+(?:snapshot|database|knowledge)\s+(?:has|does)\s+not)\b|"
    r"本地.{0,10}(?:未收录|未检索到|没有收录|无记录|未找到)|知识库.{0,8}(?:未收录|没有|未找到)",
    re.IGNORECASE,
)
NEGATION_RE = re.compile(
    r"(?i)(?:\bno\b(?!\s+(?:further|other|additional))|non-?vector|not\s+(?:a\s+)?vector|"
    r"不是.{0,8}媒介|非媒介|不能传播|不传播)"
)


def _compact_text(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _norm_id(value: str) -> str:
    return str(value or "").strip().strip(".,;:)]}").lower()


def _payload_text(observed: Iterable[Dict[str, Any]]) -> str:
    parts: List[str] = []
    for item in observed or []:
        if not isinstance(item, dict) or item.get("is_error"):
            continue
        text = item.get("text")
        if isinstance(text, str) and text:
            parts.append(text)
        elif item.get("payload") is not None:
            try:
                parts.append(json.dumps(item["payload"], ensure_ascii=False, sort_keys=True))
            except (TypeError, ValueError):
                pass
    return "\n".join(parts)


def _tool_texts(observed: Iterable[Dict[str, Any]], predicate) -> str:
    parts: List[str] = []
    for item in observed or []:
        if not isinstance(item, dict) or item.get("is_error"):
            continue
        tool = str(item.get("tool") or "")
        if not predicate(tool, item):
            continue
        text = item.get("text")
        if isinstance(text, str) and text:
            parts.append(text)
        elif item.get("payload") is not None:
            try:
                parts.append(json.dumps(item["payload"], ensure_ascii=False, sort_keys=True))
            except (TypeError, ValueError):
                pass
    return "\n".join(parts)


def _external_evidence_text(observed: Iterable[Dict[str, Any]]) -> str:
    return _tool_texts(observed, lambda tool, item: tool.startswith(EXTERNAL_TOOL_PREFIXES))


def _local_literature_text(observed: Iterable[Dict[str, Any]]) -> str:
    def is_local(tool: str, item: Dict[str, Any]) -> bool:
        if tool.startswith(LOCAL_LITERATURE_DATASETS) or tool in KNOWLEDGE_TOOLS:
            return True
        payload = item.get("payload")
        data = payload.get("data") if isinstance(payload, dict) else None
        meta = data.get("meta") if isinstance(data, dict) else None
        dataset = meta.get("dataset") if isinstance(meta, dict) else None
        if dataset in LOCAL_LITERATURE_DATASETS:
            return True
        return isinstance(data, dict) and data.get("dataset") in LOCAL_LITERATURE_DATASETS

    return _tool_texts(observed, is_local)


def _knowledge_evidence_audit(observed: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Summarise RAG tool provenance, citation validity and evidence strength."""
    tools_used: List[str] = []
    source_count = 0
    citation_valid = True
    invalid_citations: List[int] = []
    weak = False
    fulltext_items = 0
    abstract_only_items = 0
    routes: List[str] = []
    for item in observed or []:
        if not isinstance(item, dict) or item.get("is_error"):
            continue
        tool = str(item.get("tool") or "")
        if tool not in KNOWLEDGE_TOOLS:
            continue
        if tool not in tools_used:
            tools_used.append(tool)
        payload = item.get("payload")
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            continue
        if tool == "knowledge_query":
            rows = data.get("sources") if isinstance(data.get("sources"), list) else []
            source_count += len(rows)
            if data.get("route"):
                routes.append(str(data.get("route")))
            invalid = data.get("invalid_citations")
            if isinstance(invalid, list) and invalid:
                citation_valid = False
                for value in invalid[:20]:
                    try:
                        n = int(value)
                    except (TypeError, ValueError):
                        continue
                    if n not in invalid_citations:
                        invalid_citations.append(n)
            if data.get("citation_valid") is False:
                citation_valid = False
            ev = data.get("evidence") if isinstance(data.get("evidence"), dict) else {}
            if ev.get("weak"):
                weak = True
        elif tool == "knowledge_search":
            rows = data.get("results") if isinstance(data.get("results"), list) else []
            source_count += len(rows)
        elif tool == "literature_fulltext":
            rows = data.get("items") if isinstance(data.get("items"), list) else []
            source_count += len(rows)
            for row in rows:
                if not isinstance(row, dict):
                    continue
                if row.get("evidence_level") == "curated_fulltext_extract":
                    fulltext_items += 1
                elif row.get("evidence_level") == "abstract_only":
                    abstract_only_items += 1
    return {
        "tools_used": tools_used,
        "source_count": source_count,
        "citation_valid": citation_valid,
        "invalid_citations": sorted(invalid_citations)[:20],
        "evidence_weak": bool(weak),
        "routes": routes[:4],
        "fulltext_extract_items": fulltext_items,
        "abstract_only_items": abstract_only_items,
    }


def _answer_identifiers(answer: str) -> Tuple[List[str], List[str]]:
    dois = [_norm_id(m.group(0)) for m in DOI_RE.finditer(answer or "")]
    pmids = ["pmid:" + m.group(1) for m in PMID_RE.finditer(answer or "")]
    seen: List[str] = []
    for item in dois + pmids:
        if item and item not in seen:
            seen.append(item)
    return [x for x in seen if x.startswith("10.")], [x for x in seen if x.startswith("pmid:")]


def _identifier_in_evidence(identifier: str, evidence_text: str) -> bool:
    if not identifier:
        return False
    if identifier.startswith("10."):
        return identifier in (evidence_text or "").lower()
    digits = identifier.split(":", 1)[1]
    if not digits:
        return False
    if re.search(r'(?i)"?pmid"?\s*[:=]\s*"?%s\b' % re.escape(digits), evidence_text or ""):
        return True
    return re.search(r"(?<!\d)%s(?!\d)" % re.escape(digits), evidence_text or "") is not None


def _find_accessions(text: str) -> List[str]:
    out: List[str] = []
    for m in ACCESSION_RE.finditer(text or ""):
        token = m.group(0)
        if token not in out:
            out.append(token)
    return out


def _normalise_number(value: str) -> str:
    return str(value or "").replace(",", "").replace("，", "").strip()


def _number_in_evidence(number: str, evidence_text: str) -> bool:
    if not number:
        return False
    compact = re.sub(r"[,，]", "", evidence_text or "")
    return re.search(r"(?<!\d)%s(?!\d)" % re.escape(number), compact) is not None


def _collect_observed_datasets(observed: Iterable[Dict[str, Any]]) -> set:
    names = set()
    for item in observed or []:
        if not isinstance(item, dict) or item.get("is_error"):
            continue
        payload = item.get("payload")
        if isinstance(payload, dict):
            data = payload.get("data")
            if isinstance(data, dict):
                meta = data.get("meta")
                if isinstance(meta, dict) and meta.get("dataset"):
                    names.add(str(meta["dataset"]))
                if isinstance(data.get("dataset"), str):
                    names.add(data["dataset"])
        if item.get("tool"):
            names.add(str(item["tool"]))
    return names


def _profile_sections(observed: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    sections: List[Dict[str, Any]] = []
    for item in observed or []:
        if not isinstance(item, dict) or item.get("is_error"):
            continue
        payload = item.get("payload")
        if not isinstance(payload, dict):
            continue
        data = payload.get("data")
        if not isinstance(data, dict):
            continue
        sec = data.get("sections") if isinstance(data.get("sections"), dict) else data
        if isinstance(sec, dict) and ("hosts" in sec or "vectors" in sec):
            sections.append(sec)
    return sections


def _virus_labels(payload: Any, query: str) -> List[str]:
    labels: List[str] = []

    def add(value: Any) -> None:
        if isinstance(value, str):
            v = value.strip()
            if v and len(v) >= 3 and v.casefold() not in {x.casefold() for x in labels}:
                labels.append(v)

    add(query)
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, dict):
            for key in ("canonical", "ictv_species", "common_name", "name", "species"):
                add(data.get(key))
            ident = data.get("identity")
            if isinstance(ident, dict):
                for key in ("common_name", "abbreviation", "species", "chinese", "ictv_species"):
                    add(ident.get(key))
        elif isinstance(data, list):
            for row in data[:10]:
                if isinstance(row, dict):
                    for key in ("ICTV_Name", "Common_Name", "Abbreviation"):
                        add(row.get(key))
    return labels


def _compared_virus_entities(question: str, observed: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Return distinct virus queries seen in profile-like tool calls for compare questions."""
    if not COMPARE_RE.search(question or ""):
        return []
    entities: List[Dict[str, Any]] = []
    seen = set()
    for item in observed or []:
        if not isinstance(item, dict) or item.get("is_error"):
            continue
        tool = str(item.get("tool") or "")
        if tool not in ("virus_profile", "get_structures", "resolve_virus_name", "get_sequence"):
            continue
        args = item.get("arguments") if isinstance(item.get("arguments"), dict) else {}
        query = args.get("name") or args.get("query") or args.get("accessions") or ""
        if not isinstance(query, str) or not query.strip():
            continue
        key = (tool.split("_")[0], query.casefold())
        if key in seen:
            continue
        seen.add(key)
        labels = _virus_labels(item.get("payload"), query.strip())
        if labels:
            entities.append({"query": query.strip(), "labels": labels})
    return entities[:8]


def describe_evidence_scope(observed: Optional[List[Dict[str, Any]]],
                            answer: str) -> Dict[str, Any]:
    """Classify the evidence basis of an answer from successful tools actually used."""
    observed = observed or []
    counts = {"local_records": 0, "local_knowledge": 0, "external_literature": 0,
              "tool_errors": 0}
    labels: List[str] = []
    for item in observed:
        if not isinstance(item, dict):
            continue
        tool = str(item.get("tool") or "")
        if item.get("is_error"):
            counts["tool_errors"] += 1
            continue
        if tool.startswith(EXTERNAL_TOOL_PREFIXES):
            key = "external_literature"
        elif tool in KNOWLEDGE_TOOLS:
            key = "local_knowledge"
        else:
            key = "local_records"
        counts[key] += 1
        if key not in labels:
            labels.append(key)
    has_tool_evidence = bool(labels)
    general_disclosed = bool(GENERAL_KNOWLEDGE_RE.search(answer or ""))
    local_gap = bool(LOCAL_GAP_RE.search(answer or ""))
    general = general_disclosed or (bool(observed) and not has_tool_evidence)
    sources = list(labels)
    if general and "general_knowledge" not in sources:
        sources.append("general_knowledge")
    return {
        "sources": sources,
        "counts": counts,
        "has_tool_evidence": has_tool_evidence,
        "general_knowledge": general,
        "general_knowledge_disclosed": general_disclosed,
        "local_gap_disclosed": local_gap,
    }


_COUNT_FIELDS = ("count", "n", "num", "total", "proteins", "records", "pairs",
                 "hosts", "species")


def _complete_tabular_rows(item: Dict[str, Any]) -> Optional[List[Dict[str, Any]]]:
    """Return rows only when a tabular tool result is a complete result set.

    Derived sums are accepted as verified only when the returned rows cover the
    whole table/group (not a truncated preview page), preventing coincidence
    between a claimed count and an arbitrary partial sum.
    """
    payload = item.get("payload")
    if not isinstance(payload, dict):
        return None
    limits = payload.get("limits") if isinstance(payload.get("limits"), dict) else {}
    if limits.get("truncated"):
        return None
    data = payload.get("data")
    if not isinstance(data, dict):
        return None
    rows = data.get("data")
    if not isinstance(rows, list) or not rows:
        return None
    rows = [r for r in rows if isinstance(r, dict)]
    if not rows:
        return None
    meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
    markers = 0
    for key in ("total", "total_groups", "returned"):
        value = meta.get(key)
        if isinstance(value, int):
            markers += 1
            if value != len(rows):
                return None
    if not markers:
        return None
    return rows


def _derived_row_sums(observed: Iterable[Dict[str, Any]]) -> Dict[int, Dict[str, Any]]:
    """Map verifiable sums of returned numeric count columns -> provenance."""
    out: Dict[int, Dict[str, Any]] = {}
    for item in observed or []:
        if not isinstance(item, dict) or item.get("is_error"):
            continue
        rows = _complete_tabular_rows(item)
        if not rows or len(rows) > 60:
            continue
        payload = item.get("payload")
        data = payload.get("data") if isinstance(payload, dict) else {}
        meta = data.get("meta") if isinstance(data, dict) and isinstance(data.get("meta"), dict) else {}
        dataset = str(meta.get("dataset") or item.get("tool") or "")
        values: Dict[str, List[int]] = {}
        for row in rows[:60]:
            for key, value in row.items():
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    continue
                if value < 0 or int(value) != value:
                    continue
                low = str(key).lower()
                if not (low in _COUNT_FIELDS or low.startswith("n_") or low.startswith("num_")
                        or low.endswith("_count") or low.endswith("_n")):
                    continue
                values.setdefault(str(key), []).append(int(value))
        for field, nums in values.items():
            if len(nums) < 2:
                continue
            total = sum(nums)
            if total >= 100 and total not in out:
                out[total] = {
                    "tool": str(item.get("tool") or ""),
                    "dataset": dataset,
                    "field": field,
                    "rows_summed": len(nums),
                    "sum": total,
                }
    return out



def _observed_count_totals(observed: Iterable[Dict[str, Any]]) -> Dict[str, List[int]]:
    """Collect distinct tool-reported meta.total values per dataset."""
    out: Dict[str, List[int]] = {}
    for item in observed or []:
        if not isinstance(item, dict) or item.get("is_error"):
            continue
        payload = item.get("payload")
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            continue
        meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
        total = meta.get("total")
        if isinstance(total, bool) or not isinstance(total, int) or total < 0:
            continue
        dataset = str(meta.get("dataset") or item.get("tool") or "")
        if not dataset:
            continue
        values = out.setdefault(dataset, [])
        if total not in values:
            values.append(total)
    return out



def verify_answer(question: str, answer: str,
                  steps: Optional[List[Dict[str, Any]]] = None,
                  observed: Optional[List[Dict[str, Any]]] = None,
                  citations: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Deterministically verify one final answer against this turn's evidence."""
    question = str(question or "")
    answer = str(answer or "")
    steps = steps or []
    observed = observed or []
    if not answer.strip():
        return {
            "status": "not_applicable", "needs_revision": False,
            "problems": [], "warnings": [], "unverified_claims": [],
            "evidence_requests": [], "checks": {}, "issues": [],
            "claims": [], "conflicts": [], "high_risk_warnings": [],
            "verifier_version": "pvdp-verify-v2",
        }

    evidence_text = _payload_text(observed)
    answer_lower = answer.casefold()
    problems: List[str] = []
    warnings: List[str] = []
    issues: List[str] = []
    unverified_claims: List[Dict[str, str]] = []
    evidence_requests: List[Dict[str, str]] = []
    checks: Dict[str, Any] = {}
    high_risk_warnings: List[str] = []

    def add_high_risk(message: str) -> None:
        text = str(message or "")[:300]
        if text and text not in high_risk_warnings:
            high_risk_warnings.append(text)

    def add_unverified(kind: str, claim: str, reason: str) -> None:
        entry = {"type": kind, "claim": str(claim)[:240], "reason": str(reason)[:240]}
        if entry not in unverified_claims:
            unverified_claims.append(entry)

    def add_evidence_request(kind: str, value: str, reason: str) -> None:
        entry = {"type": kind, "value": str(value)[:200], "reason": str(reason)[:200]}
        if entry not in evidence_requests:
            evidence_requests.append(entry)

    # 1) Citation identifiers (DOI / PMID) must be present in this turn's tool data.
    dois, pmids = _answer_identifiers(answer)
    identifiers = dois + pmids
    missing_identifiers = [x for x in identifiers
                           if not _identifier_in_evidence(x, evidence_text)]
    matched_identifiers = len(identifiers) - len(missing_identifiers)
    checks["identifiers"] = {
        "total": len(identifiers), "matched": matched_identifiers,
        "missing": missing_identifiers[:20],
    }
    for ident in missing_identifiers[:8]:
        msg = "citation identifier %s is not present in this turn's tool results" % ident
        issues.append(msg)
        warnings.append(msg)
        add_unverified("identifier", ident, "not found in this turn's tool results")
        add_evidence_request("citation", ident, "verify with a tool or remove the citation")

    # 2) Explicit accessions requested by the user must be covered.
    requested_accessions = _find_accessions(question)
    missing_accessions = [a for a in requested_accessions
                          if not re.search(r"(?<![A-Za-z0-9_.])%s(?![A-Za-z0-9_.])" % re.escape(a),
                                           answer, re.IGNORECASE)]
    unobserved_accessions = [a for a in requested_accessions
                             if evidence_text and not re.search(
                                 r"(?<![A-Za-z0-9_.])%s(?![A-Za-z0-9_.])" % re.escape(a),
                                 evidence_text, re.IGNORECASE)]
    checks["accessions"] = {
        "requested": requested_accessions,
        "missing_in_answer": missing_accessions,
        "unobserved_in_tools": unobserved_accessions,
    }
    for acc in missing_accessions:
        msg = "requested accession %s is missing from the answer" % acc
        problems.append(msg)
        issues.append(msg)
        add_evidence_request("accession", acc, "requested accession is missing from the answer")
    for acc in unobserved_accessions:
        warnings.append("accession %s was not observed in tool results" % acc)
        add_unverified("accession", acc, "not observed in this turn's tool results")

    # 3) Comparison questions: every virus resolved/queried should be covered.
    compared = _compared_virus_entities(question, observed)
    missing_entities: List[str] = []
    if len(compared) >= 2:
        for entity in compared:
            labels = [v for v in entity["labels"] if len(v) >= 3]
            if not any(v.casefold() in answer_lower for v in labels):
                missing_entities.append(str(entity["query"]))
    checks["entities"] = {
        "compared": [e["query"] for e in compared],
        "missing_in_answer": missing_entities,
    }
    for name in missing_entities:
        msg = "compared entity %s is not covered in the answer" % name
        problems.append(msg)
        issues.append(msg)
        add_evidence_request("entity", name, "compared entity is missing from the answer")

    # 4) Count-like claims should be traceable to returned tool data or the question.
    #    Small counts (e.g. "5 pairs" grouped from a returned table) are often
    #    derived values, so only audit count-like claims >= 100.
    claim_numbers: List[str] = []
    if evidence_text:
        count_text = re.sub(r"(?<=\d)[  ]+(?=\d{3}(?!\d))", "", answer)
        for m in COUNT_CLAIM_RE.finditer(count_text):
            raw = m.group(0)
            num = _normalise_number(m.group(1))
            try:
                if not num or int(num) < 100:
                    continue
            except ValueError:
                continue
            if raw.casefold() not in {x.casefold() for x in claim_numbers}:
                claim_numbers.append(raw)
        unmatched_numbers = []
        derived_matched: List[Dict[str, Any]] = []
        derived_sums = _derived_row_sums(observed)
        count_totals = _observed_count_totals(observed)
        derived_differences: Dict[int, Dict[str, Any]] = {}
        for dataset, totals in count_totals.items():
            for i, first in enumerate(totals):
                for second in totals[i + 1:]:
                    high, low = max(first, second), min(first, second)
                    diff = high - low
                    if diff >= 100 and diff not in derived_differences:
                        derived_differences[diff] = {
                            "kind": "difference", "dataset": dataset,
                            "left": high, "right": low, "value": diff,
                        }
        arithmetic_numbers = _arithmetic_verified_numbers(answer)
        for raw in claim_numbers:
            m = COUNT_CLAIM_RE.search(raw)
            num = _normalise_number(m.group(1)) if m else ""
            if not num:
                continue
            if _number_in_evidence(num, evidence_text) or _number_in_evidence(num, question):
                continue
            if _normalise_number(num) in arithmetic_numbers:
                derived_matched.append({"claim": raw, "kind": "arithmetic"})
                continue
            try:
                num_int = int(num)
            except ValueError:
                num_int = None
            if num_int is not None and num_int in derived_sums:
                derived_matched.append({"claim": raw, "kind": "sum", **derived_sums[num_int]})
                continue
            if num_int is not None and num_int in derived_differences:
                derived_matched.append({"claim": raw, **derived_differences[num_int]})
                continue
            unmatched_numbers.append(raw)
        checks["numbers"] = {
            "total": len(claim_numbers), "unmatched": unmatched_numbers[:20],
            "derived_matched": derived_matched[:10],
        }
        for raw in unmatched_numbers[:8]:
            msg = "count claim '%s' was not found in this turn's tool results" % raw
            warnings.append(msg)
            add_high_risk(msg)
            add_unverified("number", raw, "not found in this turn's tool results")
    else:
        checks["numbers"] = {"total": 0, "unmatched": []}

    # 5) Workflow caveats for host-range and vector claims.
    caveat_warnings: List[str] = []
    for sec in _profile_sections(observed):
        hosts = sec.get("hosts")
        if isinstance(hosts, dict) and HOST_Q_RE.search(question):
            num_hosts = hosts.get("num_hosts")
            quality = hosts.get("quality") if isinstance(hosts.get("quality"), dict) else {}
            if isinstance(num_hosts, int) and quality:
                raw_num = str(num_hosts)
                if re.search(r"(?<!\d)%s(?!\d)" % raw_num, answer) and not re.search(
                    r"host[_\s-]*list|host list|entries?|条目|分号|not\s+(?:a\s+)?(?:deduplicat|species)|不是.{0,8}物种|非去重",
                    answer, re.IGNORECASE,
                ):
                    msg = "raw host count %d is reported without the Host_List entry/non-deduplicated caveat" % num_hosts
                    caveat_warnings.append(msg)
        vectors = sec.get("vectors")
        if isinstance(vectors, dict) and VECTOR_Q_RE.search(question):
            rows = vectors.get("samples") or vectors.get("rows") or []
            statuses = []
            if isinstance(rows, list):
                for row in rows:
                    if isinstance(row, dict) and row.get("evidence_status"):
                        statuses.append(str(row["evidence_status"]))
            if "legacy_unverified" in statuses and not re.search(
                r"legacy[_\s-]*unverified|unverified|未验证|证据(?:等级|状态)", answer, re.IGNORECASE
            ):
                caveat_warnings.append(
                    "vector records include legacy_unverified evidence but the answer does not state the evidence status")
    if caveat_warnings:
        checks["caveats"] = {"missing": caveat_warnings}
        warnings.extend(caveat_warnings)
        for msg in caveat_warnings:
            add_high_risk(msg)
            add_unverified("caveat", msg, "required evidence caveat is missing")
    else:
        checks["caveats"] = {"missing": []}

    # 6) Nonvector polarity check for the known TYLCV/Trialeurodes trap.
    if re.search(r"trialeurodes\s+vaporariorum", question, re.IGNORECASE) and \
            re.search(r"vector|媒介|传播", question, re.IGNORECASE):
        negated = bool(NEGATION_RE.search(answer))
        checks["nonvector_polarity"] = {
            "subject": "Trialeurodes vaporariorum", "negated": negated,
        }
        if not negated:
            msg = "Trialeurodes vaporariorum must be stated as a nonvector / not a vector"
            problems.append(msg)
            issues.append(msg)
            add_evidence_request("rule", "Trialeurodes vaporariorum nonvector polarity", msg)

    # 7) External literature citations should be labelled as external evidence.
    external_text = _external_evidence_text(observed)
    local_lit_text = _local_literature_text(observed)
    external_only = [ident for ident in identifiers
                     if _identifier_in_evidence(ident, external_text)
                     and not _identifier_in_evidence(ident, local_lit_text)]
    labelled_external = bool(EXTERNAL_LABEL_RE.search(DOI_RE.sub(" ", answer))) if external_only else True
    checks["external_sources"] = {"external_only_ids": external_only, "labelled": labelled_external}
    if external_only and not labelled_external:
        msg = "external literature citation(s) %s are not labelled as external evidence" % (
            ", ".join(external_only[:4]))
        warnings.append(msg)
        for ident in external_only[:4]:
            add_unverified("source", ident, "external citation is not labelled as external")

    # 8) Dataset coverage hints: explicit dataset ids in the question that were neither
    #    queried nor mentioned in the answer are a warning (not a hard failure).
    try:
        from .pvdp_reference import business_context
        requested_datasets = business_context(question)
    except Exception:
        requested_datasets = []
    observed_datasets = _collect_observed_datasets(observed)
    missing_datasets = [ds for ds in requested_datasets
                        if ds not in observed_datasets and ds.casefold() not in answer_lower]
    checks["datasets"] = {"requested": requested_datasets, "not_retrieved_or_mentioned": missing_datasets}
    for ds in missing_datasets:
        warnings.append("dataset %s was requested but not retrieved or mentioned" % ds)
        add_unverified("dataset", ds, "requested dataset was not retrieved or mentioned")

    if missing_identifiers:
        # Unsupported citation IDs are a revision-worthy issue: either verify via a
        # tool or remove the citation.
        for ident in missing_identifiers[:4]:
            msg = "verify or remove citation identifier %s (not found in tool results)" % ident
            if msg not in issues:
                issues.append(msg)

    # 8b) RAG knowledge evidence: surface invalid RAG fragment citations and weak coverage.
    knowledge_audit = _knowledge_evidence_audit(observed)
    checks["knowledge_evidence"] = knowledge_audit
    if not knowledge_audit["citation_valid"]:
        bad = ", ".join("[%d]" % n for n in knowledge_audit["invalid_citations"][:8])
        msg = ("RAG knowledge_query reported invalid fragment citation markers%s"
               % ((": " + bad) if bad else ""))
        warnings.append(msg)
        add_high_risk(msg)
        add_unverified("rag_citation", bad or "invalid fragment markers",
                       "RAG service citation_valid=false")
        add_evidence_request("knowledge", "valid RAG fragment citation",
                             "re-check or drop claims supported only by invalid RAG citations")
    if knowledge_audit["evidence_weak"]:
        msg = "RAG knowledge evidence coverage was rated weak for this question"
        warnings.append(msg)
        add_high_risk(msg)
        add_unverified("rag_coverage", "weak RAG evidence coverage",
                       "knowledge_query evidence.weak=true")

    # 9) Fixed-stage workflow contracts for high-frequency task shapes.
    contract = evaluate_contracts(question, answer, observed, checks)
    checks["workflow_contract"] = contract
    if contract.get("problems"):
        for msg in contract["problems"]:
            if msg not in problems:
                problems.append(msg)
            if msg not in issues:
                issues.append(msg)
    if contract.get("warnings"):
        for msg in contract["warnings"]:
            if msg not in warnings:
                warnings.append(msg)

    # 10) Claim-level citation support and multi-source conflict contract.
    verified_numbers = []
    for item in (checks.get("numbers") or {}).get("derived_matched") or []:
        if not isinstance(item, dict):
            continue
        if item.get("sum") is not None:
            verified_numbers.append(str(item["sum"]))
        elif item.get("value") is not None:
            verified_numbers.append(str(item["value"]))
        else:
            verified_numbers.append(str(item.get("claim") or ""))
    claims_list = evaluate_claims(
        answer, citations=citations, observed=observed,
        verified_numbers=verified_numbers)
    claims_summary = summarize_claims(claims_list)
    checks["claims"] = claims_summary
    high_risk_claims = [c for c in claims_list if isinstance(c, dict) and c.get("high_risk")]
    if high_risk_claims:
        msg = ("claim-level verification flagged %d high-risk unsupported or uncited claim(s)"
               % len(high_risk_claims))
        if msg not in warnings:
            warnings.append(msg)
        add_high_risk(msg)
        for claim in high_risk_claims[:5]:
            claim_text = str(claim.get("claim") or "")[:160]
            detail = "; ".join(str(x) for x in (claim.get("limitations") or []))[:160]
            issue = "unsupported claim: %s" % claim_text
            if issue not in issues:
                issues.append(issue)
            add_unverified("claim", claim_text, detail or "claim support check failed")
    conflict_list = detect_conflicts(question, answer, observed, citations=citations)
    conflict_summary = summarize_conflicts(conflict_list)
    checks["conflicts"] = conflict_summary
    if conflict_summary.get("high_risk"):
        msg = ("%d unresolved source conflict(s) were not disclosed in the answer"
               % conflict_summary["high_risk"])
        if msg not in warnings:
            warnings.append(msg)
        add_high_risk(msg)
        add_evidence_request("conflict", "unresolved source conflict",
                             "report conflicting sources, snapshots and unresolved status")
    status = "failed" if problems else ("warning" if warnings else "passed")
    needs_revision = bool(problems or missing_identifiers or high_risk_warnings)
    return {
        "status": status,
        "needs_revision": needs_revision,
        "problems": problems,
        "warnings": warnings,
        "unverified_claims": unverified_claims[:30],
        "evidence_requests": evidence_requests[:20],
        "checks": checks,
        "issues": issues[:12],
        "claims": claims_list,
        "conflicts": conflict_list,
        "high_risk_warnings": high_risk_warnings[:12],
        "verifier_version": "pvdp-verify-v2",
    }
