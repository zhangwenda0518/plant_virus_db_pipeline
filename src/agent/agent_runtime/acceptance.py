# -*- coding: utf-8 -*-
"""Deliverable acceptance gate for PVDP agent answers (deterministic).

This is the "交卷验收" layer: before an answer is surfaced as final/accepted,
check that it satisfies the verification evidence and any explicit deliverable
contract supplied by the caller/project.

Contract keys (all optional, strict):
- ``require_tools`` (bool): at least one successful tool result is required.
- ``require_citations`` (bool): at least one citation marker is required.
- ``min_citations`` (int 0..50): minimum distinct citation markers.
- ``required_terms`` (list[str]): terms that must appear (case-insensitive).
- ``forbid_phrases`` (list[str]): phrases that must not appear (case-insensitive).
- ``min_answer_chars`` (int 0..100000): minimum answer length.
- ``forbid_truncated`` (bool): reject truncated answers.

Base checks always run when evaluation is enabled:
- non-empty answer;
- verification passed/clean (no failed status / unresolved revision issues /
  high-risk warnings / unsupported high-risk claims / unresolved conflicts);
- truncated answers are marked incomplete (advisory; does not force a revision
  loop because truncation retry is handled separately in the agent loop).

The evaluator never calls a model and never mutates state.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

CONTRACT_KEYS = {
    "require_tools", "require_citations", "min_citations",
    "required_terms", "forbid_phrases", "min_answer_chars", "forbid_truncated",
}
CITATION_MARKER_RE = re.compile(r"\[[A-Za-z]?\d+(?:\s*,\s*[A-Za-z]?\d+)*\]")
MAX_TERMS = 12


def normalize_contract(raw: Any) -> Dict[str, Any]:
    """Validate an optional caller acceptance contract (raises ValueError)."""
    if raw in (None, "", {}):
        return {}
    if not isinstance(raw, dict):
        raise ValueError("acceptance must be an object")
    unknown = sorted(set(raw.keys()) - CONTRACT_KEYS)
    if unknown:
        raise ValueError("unknown acceptance field(s): %s" % ", ".join(unknown))
    out: Dict[str, Any] = {}
    for key in ("require_tools", "require_citations", "forbid_truncated"):
        if key in raw:
            if not isinstance(raw[key], bool):
                raise ValueError("acceptance.%s must be a boolean" % key)
            out[key] = bool(raw[key])
    if "min_citations" in raw:
        value = raw["min_citations"]
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 50:
            raise ValueError("acceptance.min_citations must be an integer 0..50")
        out["min_citations"] = int(value)
    if "min_answer_chars" in raw:
        value = raw["min_answer_chars"]
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 100000:
            raise ValueError("acceptance.min_answer_chars must be an integer 0..100000")
        out["min_answer_chars"] = int(value)
    for key in ("required_terms", "forbid_phrases"):
        if key in raw:
            value = raw[key]
            if not isinstance(value, list) or len(value) > MAX_TERMS:
                raise ValueError("acceptance.%s must be a list of at most %d strings"
                                 % (key, MAX_TERMS))
            cleaned: List[str] = []
            for item in value:
                if not isinstance(item, str) or not item.strip() or len(item) > 200:
                    raise ValueError("acceptance.%s entries must be non-empty strings <=200 chars"
                                     % key)
                cleaned.append(item.strip())
            out[key] = cleaned
    # If min_citations is requested without require_citations, treat it as a
    # citation requirement as well.
    if out.get("min_citations", 0) > 0 and "require_citations" not in out:
        out["require_citations"] = True
    return out


def _distinct_citations(answer: str) -> List[str]:
    refs: List[str] = []
    for match in CITATION_MARKER_RE.finditer(str(answer or "")):
        for piece in match.group(0)[1:-1].split(","):
            ref = piece.strip()
            if ref and ref not in refs:
                refs.append(ref)
    return refs


def evaluate_acceptance(
    question: str,
    answer: str,
    *,
    steps: Optional[List[Dict[str, Any]]] = None,
    verification: Optional[Dict[str, Any]] = None,
    contract: Optional[Dict[str, Any]] = None,
    mode: str = "fast",
    truncated: bool = False,
    goal_state: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Evaluate deliverable acceptance deterministically (no model calls)."""
    try:
        normalized = normalize_contract(contract)
    except ValueError:
        normalized = {}
    answer_text = str(answer or "")
    ver = verification if isinstance(verification, dict) else {}
    steps = steps if isinstance(steps, list) else []
    issues: List[str] = []
    advisory: List[str] = []
    contract_issues: List[str] = []
    checks: Dict[str, Any] = {}
    gate_sources: List[str] = []

    # 1) answer present
    answer_present = bool(answer_text.strip())
    checks["answer_present"] = answer_present
    if not answer_present:
        issues.append("acceptance: answer is empty")
        gate_sources.append("answer")

    # 2) verification evidence
    ver_status = str(ver.get("status") or "")
    problems = [str(x) for x in (ver.get("problems") or []) if str(x)]
    ver_issues = [str(x) for x in (ver.get("issues") or []) if str(x)]
    high_risk = [str(x) for x in (ver.get("high_risk_warnings") or []) if str(x)]
    claims = ver.get("claims") if isinstance(ver.get("claims"), list) else []
    unsupported_claims = []
    for claim in claims:
        if not isinstance(claim, dict):
            continue
        status = str(claim.get("support_status") or "").lower()
        if status == "unsupported" or (claim.get("high_risk") and status not in ("supported",)):
            unsupported_claims.append(str(claim.get("claim") or "")[:160])
    conflict_check = ((ver.get("checks") or {}).get("conflicts")
                      if isinstance(ver.get("checks"), dict) else None)
    conflict_high = 0
    if isinstance(conflict_check, dict):
        try:
            conflict_high = int(conflict_check.get("high_risk") or 0)
        except (TypeError, ValueError):
            conflict_high = 0
    checks["verification"] = {
        "status": ver_status,
        "needs_revision": bool(ver.get("needs_revision")),
        "problems": len(problems),
        "issues": len(ver_issues),
        "high_risk_warnings": len(high_risk),
        "unsupported_claims": len(unsupported_claims),
        "conflict_high_risk": conflict_high,
        "downgraded": bool(ver.get("downgraded")),
    }
    verification_gate_failed = False
    if ver_status == "failed" or problems or bool(ver.get("needs_revision")):
        verification_gate_failed = True
        for msg in (issues_for := (problems or ver_issues or high_risk or
                                   ["verification did not pass (%s)" % (ver_status or "unknown")]))[:4]:
            text = "acceptance: verification gap: %s" % msg
            if text not in issues:
                issues.append(text)
    if high_risk:
        verification_gate_failed = True
        for msg in high_risk[:3]:
            text = "acceptance: high-risk verification warning: %s" % msg
            if text not in issues:
                issues.append(text)
    if unsupported_claims:
        verification_gate_failed = True
        text = "acceptance: %d unsupported claim(s)" % len(unsupported_claims)
        if text not in issues:
            issues.append(text)
    if conflict_high > 0:
        verification_gate_failed = True
        text = "acceptance: %d unresolved high-risk source conflict(s)" % conflict_high
        if text not in issues:
            issues.append(text)
    if verification_gate_failed:
        gate_sources.append("verification")

    # 3) truncation (advisory/incomplete, does not itself trigger revision)
    checks["truncated"] = bool(truncated)
    if truncated:
        advisory.append("answer was truncated by the model output limit")
        if normalized.get("forbid_truncated"):
            contract_issues.append("contract: answer is truncated (forbid_truncated)")

    # 4) contract checks
    require_tools = bool(normalized.get("require_tools"))
    successful_steps = [s for s in steps if isinstance(s, dict) and not s.get("is_error")]
    checks["require_tools"] = {"required": require_tools, "successful_tool_steps": len(successful_steps)}
    if require_tools and not successful_steps:
        contract_issues.append("contract: at least one successful tool result is required")

    citations = _distinct_citations(answer_text)
    require_citations = bool(normalized.get("require_citations"))
    min_citations = int(normalized.get("min_citations", 0) or 0)
    if require_citations and not min_citations:
        min_citations = 1
    checks["citations"] = {"markers": citations, "required": require_citations,
                           "min_required": min_citations}
    if require_citations and not citations:
        contract_issues.append("contract: citation markers are required")
    elif min_citations and len(citations) < min_citations:
        contract_issues.append("contract: at least %d distinct citations required (found %d)"
                               % (min_citations, len(citations)))

    required_terms = normalized.get("required_terms") or []
    if required_terms:
        low = answer_text.casefold()
        missing_terms = [t for t in required_terms if t.casefold() not in low]
        checks["required_terms"] = {"required": required_terms, "missing": missing_terms}
        for term in missing_terms:
            contract_issues.append("contract: required term missing: %s" % term)
    else:
        checks["required_terms"] = {"required": [], "missing": []}

    forbid = normalized.get("forbid_phrases") or []
    if forbid:
        low = answer_text.casefold()
        found = [p for p in forbid if p.casefold() in low]
        checks["forbid_phrases"] = {"forbidden": forbid, "found": found}
        for phrase in found:
            contract_issues.append("contract: forbidden phrase present: %s" % phrase)
    else:
        checks["forbid_phrases"] = {"forbidden": [], "found": []}

    min_chars = int(normalized.get("min_answer_chars", 0) or 0)
    checks["min_answer_chars"] = {"required": min_chars, "actual": len(answer_text.strip())}
    if min_chars and len(answer_text.strip()) < min_chars:
        contract_issues.append("contract: answer shorter than %d characters" % min_chars)

    for msg in contract_issues:
        if msg not in issues:
            issues.append(msg)
    if contract_issues:
        gate_sources.append("contract")

    # Revision budget should only be spent on contract issues (base verification
    # gaps already drive the existing verification revision branch).
    revise_needed: List[str] = []
    for msg in contract_issues:
        if msg not in revise_needed:
            revise_needed.append(msg)
    if verification_gate_failed and not ver.get("needs_revision"):
        for msg in issues:
            if msg.startswith("acceptance: verification") or msg.startswith("acceptance: high-risk") \
                    or "unsupported claim" in msg or "source conflict" in msg:
                if msg not in revise_needed:
                    revise_needed.append(msg)

    accepted = not issues and not advisory
    if accepted:
        status = "accepted"
    elif issues:
        status = "needs_revision"
    else:
        status = "incomplete"
    return {
        "version": "pvdp-acceptance-v1",
        "accepted": accepted,
        "status": status,
        "issues": issues[:16],
        "advisory": advisory[:8],
        "revise_needed": revise_needed[:12],
        "gate_sources": gate_sources,
        "checks": checks,
        "contract": normalized,
        "mode": str(mode or "fast"),
        "goal_status": (goal_state or {}).get("status") if isinstance(goal_state, dict) else "",
    }
