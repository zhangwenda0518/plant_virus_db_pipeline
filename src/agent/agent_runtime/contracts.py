# -*- coding: utf-8 -*-
"""Deterministic workflow contracts for high-frequency PVDP agent tasks.

Each contract defines fixed stages and checks stage outputs against the tools
and answer actually observed in the turn.  Contracts are intentionally small and
side-effect free; they complement the skill prompts with machine-checkable
criteria so important answer shapes do not depend on model compliance alone.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

COMPARE_RE = re.compile(r"\b(?:compare|comparison|versus|vs\.?|differences?)\b|比较|对比|差异", re.IGNORECASE)
HOST_Q_RE = re.compile(r"\b(?:hosts?|host range)\b|宿主|寄主", re.IGNORECASE)
VECTOR_Q_RE = re.compile(r"\b(?:vectors?|transmission|transmit|transmitted)\b|媒介|传播|传毒", re.IGNORECASE)
BRIEF_Q_RE = re.compile(
    r"\b(?:tell me about|what is|what are|profile|brief|overview|summarize|summary|hosts?|vectors?|evidence)\b|"
    r"介绍|简介|综述|宿主|寄主|媒介|证据|症状|引物|结构|概况",
    re.IGNORECASE,
)
DESIGN_PRIMER_RE = re.compile(r"\bdesign\b[^.\n]{0,40}\bprimers?\b|引物设计|设计.{0,12}引物", re.IGNORECASE)
PLAN_Q_RE = re.compile(
    r"\b(?:how (?:do i|to)|steps?|plan|guide|without submitting|explain how)\b|如何|怎么|步骤|方案|不提交",
    re.IGNORECASE,
)
ANALYSIS_Q_RE = re.compile(
    r"\b(?:taxablast|analysis|submit|pipeline|workflow|job|task|classify|orf|evolution|fold|docking)\b|"
    r"分析|提交|任务|分类|流程|工具",
    re.IGNORECASE,
)
DIFF_RE = re.compile(
    r"\b(?:differ|difference|whereas|while|however|compared with|versus|vs\.?)\b|而|相比|差异|不同|对比",
    re.IGNORECASE,
)
CONFIRM_RE = re.compile(r"\b(?:confirm|confirmation|pending|parameter|params?)\b|确认|等待|参数", re.IGNORECASE)
SUBMITTED_RE = re.compile(r"\b(?:completed|successfully submitted|job submitted|task submitted|finished)\b|已完成|已提交|提交成功", re.IGNORECASE)
MISSING_RE = re.compile(r"\b(?:not found|no record|unavailable|missing|not returned|no data|error)\b|未找到|未返回|无记录|缺失|不可用|错误", re.IGNORECASE)
TOOL_REF_RE = re.compile(r"(?:[a-z0-9_]+\.[a-z0-9_.-]+|`[a-z0-9_]+`|snapshot|dataset|tool|来源|快照|数据集|工具)", re.IGNORECASE)
STEP_LINE_RE = re.compile(r"(?m)^\s*(?:\d+[.)、]|[-*]\s+[^:\n]{2,})")


def _tool_names(observed: List[Dict[str, Any]]) -> Tuple[set, List[str]]:
    names = set()
    errors: List[str] = []
    for item in observed or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("tool") or "")
        if name:
            names.add(name)
        if item.get("is_error"):
            payload = item.get("payload")
            code = ""
            if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
                code = str(payload["error"].get("code") or "")
            if code != "confirmation_required":
                errors.append(code or "error")
    return names, errors


def _observed_datasets(observed: List[Dict[str, Any]]) -> set:
    names = set()
    for item in observed or []:
        if not isinstance(item, dict):
            continue
        args = item.get("arguments") if isinstance(item.get("arguments"), dict) else {}
        if isinstance(args.get("dataset"), str):
            names.add(args["dataset"])
        payload = item.get("payload")
        data = payload.get("data") if isinstance(payload, dict) else None
        if isinstance(data, dict):
            meta = data.get("meta")
            if isinstance(meta, dict) and isinstance(meta.get("dataset"), str):
                names.add(meta["dataset"])
            if isinstance(data.get("dataset"), str):
                names.add(data["dataset"])
    return names


def _profile_labels(observed: List[Dict[str, Any]]) -> Tuple[List[str], Dict[str, Any], Dict[str, Any]]:
    labels: List[str] = []
    hosts: Dict[str, Any] = {}
    vectors: Dict[str, Any] = {}
    for item in observed or []:
        if not isinstance(item, dict) or item.get("is_error"):
            continue
        if str(item.get("tool") or "") not in ("virus_profile", "get_structures"):
            continue
        payload = item.get("payload")
        if not isinstance(payload, dict):
            continue
        data = payload.get("data")
        if not isinstance(data, dict):
            continue
        for key in ("canonical", "ictv_species", "query"):
            value = data.get(key)
            if isinstance(value, str) and value.strip() and value.strip().casefold() not in {x.casefold() for x in labels}:
                labels.append(value.strip())
        ident = data.get("identity")
        if isinstance(ident, dict):
            for key in ("common_name", "abbreviation", "species", "chinese", "ictv_species"):
                value = ident.get(key)
                if isinstance(value, str) and value.strip() and value.strip().casefold() not in {x.casefold() for x in labels}:
                    labels.append(value.strip())
        sec = data.get("sections") if isinstance(data.get("sections"), dict) else data
        if isinstance(sec, dict):
            if isinstance(sec.get("hosts"), dict) and not hosts:
                hosts = sec["hosts"]
            if isinstance(sec.get("vectors"), dict) and not vectors:
                vectors = sec["vectors"]
    return labels, hosts, vectors


def _stage(status: str, detail: str = "") -> Dict[str, Any]:
    return {"status": status, "detail": detail}


def _evaluate_virus_brief(question: str, answer: str, observed: List[Dict[str, Any]],
                          base_checks: Dict[str, Any], tool_errors: List[str]) -> Dict[str, Any]:
    answer_lower = answer.casefold()
    labels, hosts, vectors = _profile_labels(observed)
    stages: Dict[str, Any] = {}
    problems: List[str] = []
    warnings: List[str] = []

    if labels and any(label.casefold() in answer_lower for label in labels):
        stages["identity"] = _stage("passed")
    elif labels:
        msg = "answer does not state the resolved virus identity (%s)" % labels[0]
        stages["identity"] = _stage("failed", msg)
        problems.append(msg)
    else:
        stages["identity"] = _stage("passed")

    if HOST_Q_RE.search(question):
        missing_caveats = [str(x) for x in ((base_checks.get("caveats") or {}).get("missing") or [])]
        host_caveat = any("host" in x.lower() for x in missing_caveats)
        if host_caveat:
            msg = next(x for x in missing_caveats if "host" in x.lower())
            stages["host_scope"] = _stage("warning", msg)
            warnings.append(msg)
        elif hosts or any(ds.startswith("hosts.") or ds == "associations.pairs"
                          for ds in _observed_datasets(observed)):
            stages["host_scope"] = _stage("passed")
        else:
            stages["host_scope"] = _stage("warning", "no host section was returned")
            warnings.append("host question has no host section in tool results")
    else:
        stages["host_scope"] = _stage("passed")

    if VECTOR_Q_RE.search(question):
        vector_names = []
        rows = []
        if vectors:
            rows = vectors.get("samples") or vectors.get("rows") or []
            if isinstance(rows, list):
                for row in rows:
                    if isinstance(row, dict):
                        name = row.get("vector") or row.get("name") or row.get("species")
                        if isinstance(name, str) and name and name not in vector_names:
                            vector_names.append(name)
        tool_names = {str(item.get("tool") or "") for item in observed if isinstance(item, dict)}
        datasets = _observed_datasets(observed)
        vector_tools_used = (any(name.startswith("vectors") or "vector" in name for name in tool_names)
                             or any(ds.startswith("vectors.") for ds in datasets))
        if vector_names and not any(v.casefold() in answer_lower for v in vector_names):
            msg = "answer does not name a returned vector (%s)" % vector_names[0]
            stages["vector_evidence"] = _stage("warning", msg)
            warnings.append(msg)
        elif vectors or vector_tools_used:
            stages["vector_evidence"] = _stage("passed")
        else:
            stages["vector_evidence"] = _stage("warning", "no vector section was returned")
            warnings.append("vector question has no vector section in tool results")
    else:
        stages["vector_evidence"] = _stage("passed")

    if tool_errors and not MISSING_RE.search(answer):
        msg = "tool errors occurred but the answer does not mention missing/unavailable evidence"
        stages["gaps"] = _stage("warning", msg)
        warnings.append(msg)
    else:
        stages["gaps"] = _stage("passed")

    status = "failed" if problems else ("warning" if warnings else "passed")
    return {"workflow": "virus_brief", "status": status, "stages": stages,
            "problems": problems, "warnings": warnings}


def _evaluate_compare(question: str, answer: str,
                      base_checks: Dict[str, Any]) -> Dict[str, Any]:
    answer_lower = answer.casefold()
    stages: Dict[str, Any] = {}
    problems: List[str] = []
    warnings: List[str] = []
    entities = (base_checks.get("entities") or {}).get("compared") or []
    missing = (base_checks.get("entities") or {}).get("missing_in_answer") or []
    if missing:
        msg = "comparison is missing compared entities: " + ", ".join(str(x) for x in missing)
        stages["entity_coverage"] = _stage("failed", msg)
        problems.append(msg)
    else:
        stages["entity_coverage"] = _stage("passed")

    if TOOL_REF_RE.search(answer):
        stages["evidence_consistency"] = _stage("passed")
    else:
        msg = "comparison does not cite a dataset/tool/snapshot or evidence source"
        stages["evidence_consistency"] = _stage("warning", msg)
        warnings.append(msg)

    if DIFF_RE.search(answer):
        stages["difference_explanation"] = _stage("passed")
    else:
        msg = "comparison does not state the observed difference with a contrast term"
        stages["difference_explanation"] = _stage("warning", msg)
        warnings.append(msg)

    status = "failed" if problems else ("warning" if warnings else "passed")
    return {"workflow": "multi_virus_compare", "status": status, "stages": stages,
            "problems": problems, "warnings": warnings, "entities": entities}


def _evaluate_primer_design(question: str, answer: str, observed: List[Dict[str, Any]]) -> Dict[str, Any]:
    tool_names, errors = _tool_names(observed)
    stages: Dict[str, Any] = {}
    problems: List[str] = []
    warnings: List[str] = []
    validation_tools = {"resolve_virus_name", "virus_profile", "get_sequence", "sequence_stats",
                        "fetch_document", "dataset_query"}
    if tool_names & validation_tools:
        stages["identity_sequence_validation"] = _stage("passed")
    else:
        stages["identity_sequence_validation"] = _stage("warning", "no identity/sequence validation tool was used")
        warnings.append("primer design answer has no identity/sequence validation tool call")

    confirmation_seen = "confirmation_required" in set(errors) or bool(CONFIRM_RE.search(answer))
    if confirmation_seen:
        stages["parameters_confirmation"] = _stage("passed")
    elif re.search(r"\bconfirmed|submit|design\b|设计", answer, re.IGNORECASE):
        # A design response that gives parameters without a confirmation gate is a warning.
        stages["parameters_confirmation"] = _stage("warning", "parameters/confirmation were not stated explicitly")
        warnings.append("primer design answer does not state parameters or a confirmation gate")
    else:
        stages["parameters_confirmation"] = _stage("passed")

    claims_done = bool(SUBMITTED_RE.search(answer))
    task_ids = []
    for item in observed or []:
        if not isinstance(item, dict) or item.get("is_error"):
            continue
        payload = item.get("payload")
        data = payload.get("data") if isinstance(payload, dict) else None
        if isinstance(data, dict) and data.get("task_id"):
            task_ids.append(str(data["task_id"]))
    if claims_done and not task_ids:
        msg = "answer claims the primer design completed without a returned task_id"
        stages["submission_safety"] = _stage("failed", msg)
        problems.append(msg)
    else:
        stages["submission_safety"] = _stage("passed")

    status = "failed" if problems else ("warning" if warnings else "passed")
    return {"workflow": "primer_design", "status": status, "stages": stages,
            "problems": problems, "warnings": warnings}


def _evaluate_analysis_plan(question: str, answer: str, observed: List[Dict[str, Any]]) -> Dict[str, Any]:
    stages: Dict[str, Any] = {}
    problems: List[str] = []
    warnings: List[str] = []
    tool_names, _ = _tool_names(observed)
    claims_done = bool(SUBMITTED_RE.search(answer))
    task_ids = []
    for item in observed or []:
        if not isinstance(item, dict) or item.get("is_error"):
            continue
        payload = item.get("payload")
        data = payload.get("data") if isinstance(payload, dict) else None
        if isinstance(data, dict) and data.get("task_id"):
            task_ids.append(str(data["task_id"]))
    if claims_done and not task_ids and not re.search(r"\b(?:not|did not|no job|nothing was submitted)\b|未提交|没有提交", answer, re.IGNORECASE):
        msg = "answer claims a job was submitted/completed although no task_id was returned"
        stages["no_side_effect_claim"] = _stage("failed", msg)
        problems.append(msg)
    else:
        stages["no_side_effect_claim"] = _stage("passed")

    if re.search(r"\b[a-z0-9_]+\b|参数|工具|TaxaBLAST|分析", answer) and (tool_names or re.search(r"参数|steps|步骤|tool|工具|参数", answer, re.IGNORECASE)):
        stages["tools_parameters"] = _stage("passed")
    else:
        msg = "analysis plan does not identify the tool or parameters"
        stages["tools_parameters"] = _stage("warning", msg)
        warnings.append(msg)

    if STEP_LINE_RE.search(answer):
        stages["reproducible_steps"] = _stage("passed")
    else:
        msg = "analysis plan does not provide numbered or bulleted steps"
        stages["reproducible_steps"] = _stage("warning", msg)
        warnings.append(msg)

    status = "failed" if problems else ("warning" if warnings else "passed")
    return {"workflow": "analysis_plan", "status": status, "stages": stages,
            "problems": problems, "warnings": warnings}


def evaluate_contracts(question: str, answer: str, observed: List[Dict[str, Any]],
                       base_checks: Dict[str, Any]) -> Dict[str, Any]:
    """Select and evaluate the workflow contracts relevant to this turn."""
    question = str(question or "")
    answer = str(answer or "")
    observed = observed or []
    base_checks = base_checks if isinstance(base_checks, dict) else {}
    tool_names, tool_errors = _tool_names(observed)
    selected: List[Dict[str, Any]] = []

    labels, hosts, vectors = _profile_labels(observed)
    tool_names_seen = {str(item.get("tool") or "") for item in observed if isinstance(item, dict)}
    has_profile = bool(labels or hosts or vectors or "virus_profile" in tool_names_seen)
    if observed and has_profile and (
            HOST_Q_RE.search(question) or VECTOR_Q_RE.search(question) or BRIEF_Q_RE.search(question)):
        selected.append(_evaluate_virus_brief(question, answer, observed, base_checks, tool_errors))

    entities = (base_checks.get("entities") or {}).get("compared") or []
    if COMPARE_RE.search(question) and len(entities) >= 2:
        selected.append(_evaluate_compare(question, answer, base_checks))

    if DESIGN_PRIMER_RE.search(question) or "design_primers" in tool_names:
        selected.append(_evaluate_primer_design(question, answer, observed))

    if PLAN_Q_RE.search(question) and ANALYSIS_Q_RE.search(question):
        selected.append(_evaluate_analysis_plan(question, answer, observed))

    problems: List[str] = []
    warnings: List[str] = []
    stages: Dict[str, Any] = {}
    names: List[str] = []
    for item in selected:
        names.append(item["workflow"])
        stages[item["workflow"]] = item.get("stages") or {}
        problems.extend(item.get("problems") or [])
        warnings.extend(item.get("warnings") or [])
    status = "failed" if problems else ("warning" if warnings else ("passed" if selected else "not_applicable"))
    return {
        "status": status,
        "selected": names,
        "stages": stages,
        "problems": problems,
        "warnings": warnings,
    }
