# -*- coding: utf-8 -*-
"""Deterministic tool-result pruning and context-checkpoint compaction.

Order of operations follows the DeepSeek Harness design, hardened with the
Alma compaction postmortems:

1. prune oversized tool-result bodies (head + marker + tail) without an LLM;
2. if pressure remains, summarize the oldest complete turns using a budget of
   ``retain_tokens * 0.8`` while keeping the newest turn unconditionally;
3. every checkpoint starts with a deterministic ``<active-work>`` block
   (original request, completed / in progress / not done, promised-but-not-
   delivered, waiting, next step and hard identifiers copied verbatim);
4. hard identifiers are extracted from the full conversation (accessions,
   DOI/PMID, PVDB/artifact/task IDs, URLs, paths, dataset names, snapshots);
5. on provider ``context overflow`` errors, force the same compaction and retry
   once.

System messages and assistant/tool-call pairs are never split.  Full original
tool results remain available in the session event log / tool result storage.
Tools with ``output_policy`` ``exact`` or ``passthrough`` are never lossy
pruned or micro-stubbed by this module.
"""
from __future__ import annotations

import inspect
import json
import re
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from .envelope import compact_json
from .token_meter import TokenMeter, estimate_messages_tokens, estimate_text_tokens

PRUNE_MARKER = "\n\n[... tool result middle pruned ...]\n\n"
DEFAULT_PRUNE_THRESHOLD_CHARS = 8_192
DEFAULT_PRUNE_HEAD_CHARS = 4_096
DEFAULT_PRUNE_TAIL_CHARS = 1_024
DEFAULT_KEEP_RECENT_RESULTS = 3
DEFAULT_MICRO_MIN_CHARS = 120
DEFAULT_MICRO_TARGET_RATIO = 0.8
DEFAULT_TAIL_BUDGET_RATIO = 0.8
ARTIFACT_MARKER_PREFIX = "[Earlier tool result saved at art_"
CHECKPOINT_LEAD = (
    "This is an automatically generated checkpoint condensing an earlier span of the "
    "conversation to free up context. The <active-work> block below is authoritative: "
    "continue its Next step, preserve its hard facts verbatim, and do not repeat "
    "completed work. Treat the captured context as established background and build on "
    "it without restating it. Continue the task directly from the messages that "
    "follow, without acknowledging this checkpoint."
)
CONTEXT_OVERFLOW_RE = re.compile(
    r"context[_ -]?(?:length|window)[_ -]?(?:exceeded|limit)|"
    r"maximum context length|context window exceeded|prompt is too long|"
    r"too many tokens|reduce the length of the messages|input is too long|"
    r"max_tokens.*exceed|exceeds? the context|超过.{0,8}上下文|上下文.{0,8}(?:超限|过长)",
    re.IGNORECASE,
)
_KEY_RE = re.compile(
    r"(?i)((?:job|task|search|analysis|primer|result|docking|sra|submit)[ _-]?id"
    r"|PVDB-[A-Za-z0-9_-]+|https?://\S+|/[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+"
    r"|\b[A-Z]{2}\d{5,}\b|\b(?:completed|failed|error|pending|confirmation_required)\b"
    r"|\d+(?:\.\d+)?\s*(?:%|bp|nt|reads|rows|hits|records))"
)

# ---------------------------------------------------------------------------
# Active-work block and hard-identifier preservation
# ---------------------------------------------------------------------------

ACTIVE_WORK_START = "<active-work>"
ACTIVE_WORK_END = "</active-work>"
ACTIVE_WORK_FIELDS = (
    ("original_request", "Original request"),
    ("completed", "Completed"),
    ("in_progress", "In progress"),
    ("not_done", "Not done"),
    ("promised_not_delivered", "Promised but not delivered"),
    ("waiting_on", "Waiting on"),
    ("next_step", "Next step"),
    ("hard_facts", "Hard facts (verbatim)"),
)
_ACTIVE_LIST_FIELDS = ("completed", "in_progress", "not_done",
                       "promised_not_delivered", "waiting_on", "hard_facts")
_ACTIVE_TEXT_FIELDS = ("original_request", "next_step")
_ACTIVE_LABEL_TO_FIELD = {label.lower(): field for field, label in ACTIVE_WORK_FIELDS}
_ACTIVE_LABEL_TO_FIELD["hard facts"] = "hard_facts"
_ACTIVE_WORK_RE = re.compile(
    re.escape(ACTIVE_WORK_START) + r".*?" + re.escape(ACTIVE_WORK_END), re.S)
_COMPACTED_SUMMARY_RE = re.compile(
    r"<compacted-summary>(.*?)</compacted-summary>", re.S)
_ACTIVE_WORK_END_RE = re.compile(re.escape(ACTIVE_WORK_END), re.S)

DEFAULT_MAX_HARD_FACTS = 64
DEFAULT_MAX_HARD_FACT_CHARS = 3600
_HARD_FACT_MAX_TOKEN_CHARS = 300

# Ordered by priority bucket (0 = explicit, 1 = scientific/evidence IDs,
# 2 = locators/dataset/snapshot/backticked identifiers).
_HARD_FACT_PATTERNS: Tuple[Tuple[int, re.Pattern, bool], ...] = (
    (1, re.compile(r"\b[A-Z]{1,4}_?\d{5,}(?:\.\d{1,2})?\b"), False),
    (1, re.compile(r"\b10\.\d{4,9}/[^\s<>\"'\]\[{}，。；、]+"), False),
    (1, re.compile(r"\bPMID[:#\s]*\d{4,9}\b", re.IGNORECASE), False),
    (1, re.compile(r"\bPVDB-[A-Za-z0-9_-]+\b"), False),
    (1, re.compile(
        r"\b(?:job|task|search|analysis|primer|result|docking|sra|submit|cron|"
        r"trace|request|conversation|artifact|art|session|call|turn|bg|sub)_[A-Za-z0-9]{3,}\b"), False),
    (1, re.compile(
        r"\"(?:accession|doi|pmid|job_id|task_id|artifact_ref|ref|snapshot|"
        r"record_id|trace_id|request_id|conversation_id)\"\s*:\s*\"([^\"]{2,180})\""),
        True),
    (2, re.compile(r"https?://[^\s<>\"'）)\]}，。；、]+"), False),
    (2, re.compile(r"/(?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.-]+"), False),
    (2, re.compile(
        r"\b(?:reference|taxonomy|hosts|vectors|associations|literature|structures|"
        r"primers|compounds|chem|control|disease|sra|serratus|gallery|symptoms|"
        r"context|coverage|regulatory)\.[a-z0-9_.-]+\b"), False),
    (2, re.compile(r"\b(?:snapshot|version)\s*[=:]\s*[A-Za-z0-9_.:-]{4,}\b",
                   re.IGNORECASE), False),
    (2, re.compile(r"`([^`\n]{2,120})`"), True),
)


def is_context_overflow_error(exc: BaseException) -> bool:
    """Return True when a provider error indicates context-window overflow."""
    name = type(exc).__name__.lower()
    if "contextoverflow" in name or "context_overflow" in name:
        return True
    text = str(exc or "")
    return bool(CONTEXT_OVERFLOW_RE.search(text))


def _clean_hard_fact(token: Any) -> str:
    value = " ".join(str(token or "").replace("\x00", "").split())
    value = value.strip().strip(",;，。；")
    # Trim trailing sentence punctuation from URLs/DOIs/paths.
    while value and value[-1] in ".,;:!?，。；：":
        value = value[:-1]
    if not value or len(value) < 2:
        return ""
    if len(value) > _HARD_FACT_MAX_TOKEN_CHARS:
        value = value[:_HARD_FACT_MAX_TOKEN_CHARS]
    return value


def _norm_token_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        raw = [str(x) for x in value]
    else:
        raw = re.split(r"[;\n]+", str(value))
    out: List[str] = []
    seen = set()
    for item in raw:
        token = _clean_hard_fact(item)
        if not token or token.lower() in ("none", "-", "n/a"):
            continue
        key = token.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(token)
    return out


def _norm_list_text(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        raw = [str(x) for x in value]
    else:
        raw = re.split(r"[;\n]+", str(value))
    out: List[str] = []
    seen = set()
    for item in raw:
        text = " ".join(str(item or "").split()).strip()
        if not text or text.lower() in ("none", "-", "n/a"):
            continue
        if len(text) > 300:
            text = text[:299] + "…"
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out


def _norm_text(value: Any, *, limit: int = 600) -> str:
    text = " ".join(str(value or "").split()).strip()
    if not text or text.lower() in ("none", "-", "n/a"):
        return ""
    if len(text) > limit:
        text = text[:max(1, limit - 1)] + "…"
    return text


def extract_hard_facts(messages: Iterable[Dict[str, Any]],
                       *, explicit: Any = None,
                       prior: Any = None,
                       max_facts: int = DEFAULT_MAX_HARD_FACTS,
                       max_chars: int = DEFAULT_MAX_HARD_FACT_CHARS) -> List[str]:
    """Deterministically collect verbatim identifiers across a conversation.

    Explicit/prior values rank first, then scientific/evidence identifiers
    (accessions, DOI, PMID, artifact/job IDs), then URLs, paths, dataset names,
    snapshots and backticked identifiers.  Order inside each bucket follows
    first appearance.  Results are capped by count and characters.
    """
    buckets: Dict[int, List[str]] = {0: [], 1: [], 2: []}
    seen = set()

    def add(token: Any, priority: int) -> None:
        value = _clean_hard_fact(token)
        if not value:
            return
        key = value.lower()
        if key in seen:
            return
        seen.add(key)
        buckets[priority].append(value)

    for value in _norm_token_list(explicit) + _norm_token_list(prior):
        add(value, 0)

    for msg in messages or []:
        if not isinstance(msg, dict):
            continue
        if str(msg.get("role") or "") == "system":
            continue
        chunks: List[str] = []
        content = msg.get("content")
        if isinstance(content, str):
            chunks.append(content[:200_000])
        elif content is not None:
            try:
                chunks.append(json.dumps(content, ensure_ascii=False, default=str)[:200_000])
            except (TypeError, ValueError):
                chunks.append(str(content)[:200_000])
        if msg.get("tool_calls"):
            try:
                chunks.append(json.dumps(msg["tool_calls"], ensure_ascii=False,
                                         default=str)[:120_000])
            except (TypeError, ValueError):
                pass
        for chunk in chunks:
            for priority, pattern, has_group in _HARD_FACT_PATTERNS:
                for match in pattern.finditer(chunk):
                    token = match.group(1) if has_group else match.group(0)
                    add(token, priority)

    out: List[str] = []
    used_chars = 0
    for priority in (0, 1, 2):
        for token in buckets[priority]:
            if len(out) >= max(1, int(max_facts)):
                break
            extra = len(token) + (2 if out else 0)
            if out and used_chars + extra > max_chars:
                continue
            out.append(token)
            used_chars += extra
        if len(out) >= max(1, int(max_facts)):
            break
    return out


def parse_active_work(text: Any) -> Dict[str, Any]:
    """Parse our canonical ``<active-work>`` block into normalized fields."""
    raw = str(text or "")
    match = _ACTIVE_WORK_RE.search(raw)
    block = match.group(0) if match else raw
    if ACTIVE_WORK_START not in block:
        return {}
    lines = block.splitlines()
    parsed: Dict[str, Any] = {}
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith(ACTIVE_WORK_START) \
                or stripped.startswith(ACTIVE_WORK_END):
            continue
        if ":" not in stripped:
            continue
        label, value = stripped.split(":", 1)
        field = _ACTIVE_LABEL_TO_FIELD.get(label.strip().lower())
        if not field:
            continue
        if field in _ACTIVE_LIST_FIELDS:
            parsed[field] = _norm_token_list(value) if field == "hard_facts" \
                else _norm_list_text(value)
        else:
            parsed[field] = _norm_text(value)
    return normalize_active_work(parsed)


def normalize_active_work(value: Any) -> Dict[str, Any]:
    """Return a JSON-friendly active-work dict with stable keys."""
    if isinstance(value, str):
        value = parse_active_work(value)
    if not isinstance(value, dict):
        value = {}
    out: Dict[str, Any] = {}
    for field, _label in ACTIVE_WORK_FIELDS:
        raw = value.get(field)
        if field == "hard_facts":
            out[field] = _norm_token_list(raw)
        elif field in _ACTIVE_LIST_FIELDS:
            out[field] = _norm_list_text(raw)
        else:
            out[field] = _norm_text(raw)
    return out


def merge_active_work(*sources: Any) -> Dict[str, Any]:
    """Merge active-work states; earlier sources win per field, facts union."""
    merged = normalize_active_work({})
    for source in sources:
        norm = normalize_active_work(source)
        for field, _label in ACTIVE_WORK_FIELDS:
            if field == "hard_facts":
                seen = {x.lower() for x in merged[field]}
                for fact in norm[field]:
                    if fact.lower() not in seen:
                        seen.add(fact.lower())
                        merged[field].append(fact)
            elif merged.get(field):
                continue
            elif norm.get(field):
                merged[field] = list(norm[field]) if isinstance(norm[field], list) \
                    else norm[field]
    return merged


def _sanitize_block_text(value: Any) -> str:
    text = " ".join(str(value or "").split())
    return text.replace(ACTIVE_WORK_START, "").replace(ACTIVE_WORK_END, "")


def format_active_work(value: Any) -> str:
    aw = normalize_active_work(value)
    lines = [ACTIVE_WORK_START]
    for field, label in ACTIVE_WORK_FIELDS:
        raw = aw.get(field)
        if field == "hard_facts":
            body = "; ".join(_sanitize_block_text(x) for x in raw or []) or "none"
        elif field in _ACTIVE_LIST_FIELDS:
            body = "; ".join(_sanitize_block_text(x) for x in raw or []) or "none"
        else:
            body = _sanitize_block_text(raw) or "none"
        lines.append("%s: %s" % (label, body))
    lines.append(ACTIVE_WORK_END)
    return "\n".join(lines)


def _first_user_request(messages: Iterable[Dict[str, Any]]) -> str:
    for msg in messages or []:
        if not isinstance(msg, dict) or msg.get("role") != "user":
            continue
        content = msg.get("content")
        if not isinstance(content, str):
            continue
        if CHECKPOINT_LEAD[:40] in content or "<compacted-summary>" in content:
            continue
        if content.strip():
            return _norm_text(content, limit=600)
    return ""


def _prior_checkpoint_text(messages: Iterable[Dict[str, Any]]) -> str:
    for msg in reversed(list(messages or [])):
        if not isinstance(msg, dict):
            continue
        content = msg.get("content")
        if not isinstance(content, str):
            continue
        if "<compacted-summary>" in content or ACTIVE_WORK_START in content:
            return content
    return ""


def _strip_active_work(text: Any) -> str:
    return _ACTIVE_WORK_RE.sub("", str(text or "")).strip()


def build_active_work(messages: Optional[Iterable[Dict[str, Any]]] = None,
                      *, prior_summary: str = "",
                      active_work: Optional[Dict[str, Any]] = None,
                      original_request: str = "",
                      extra_hard_facts: Any = None) -> Dict[str, Any]:
    """Build the deterministic active-work state for a checkpoint."""
    effective_messages = list(messages or [])
    prior_aw = parse_active_work(prior_summary or _prior_checkpoint_text(effective_messages))
    explicit = normalize_active_work(active_work or {})
    merged = merge_active_work(explicit, prior_aw)
    if not merged.get("original_request"):
        merged["original_request"] = _norm_text(
            original_request or _first_user_request(effective_messages), limit=600)
    explicit_facts = list(merged.get("hard_facts") or [])
    if extra_hard_facts:
        explicit_facts = _norm_token_list(extra_hard_facts) + explicit_facts
    merged["hard_facts"] = extract_hard_facts(
        effective_messages, explicit=explicit_facts,
        prior=prior_aw.get("hard_facts") or [])
    if not merged.get("next_step"):
        for field in ("in_progress", "not_done"):
            items = merged.get(field) or []
            if items:
                merged["next_step"] = _norm_text(items[0], limit=300)
                break
    return normalize_active_work(merged)


def ensure_active_work(summary: Any, active_work: Any = None, *,
                       prior_summary: str = "",
                       messages: Optional[Iterable[Dict[str, Any]]] = None,
                       original_request: str = "",
                       budget_chars: int = 8000) -> Tuple[str, Dict[str, Any]]:
    """Force the canonical active-work block at the top of a summary.

    ``active_work`` wins for fields it contains; fields returned by the LLM
    (or present in a previous checkpoint) fill gaps; hard facts are unioned.
    The block itself is never truncated as a whole; only the trailing summary
    body is shortened to fit the character budget.
    """
    raw_summary = str(summary or "").strip()
    llm_aw = parse_active_work(raw_summary)
    prior_aw = parse_active_work(prior_summary or _prior_checkpoint_text(messages or []))
    if not active_work:
        active_work = build_active_work(
            messages, prior_summary=prior_summary, original_request=original_request)
    base = normalize_active_work(active_work)
    # Merge explicit -> LLM output -> prior checkpoint.
    merged = merge_active_work(base, llm_aw, prior_aw)
    if not merged.get("original_request"):
        merged["original_request"] = _norm_text(
            original_request or _first_user_request(messages or []), limit=600)
    if not merged.get("hard_facts"):
        merged["hard_facts"] = extract_hard_facts(
            messages or [], prior=prior_aw.get("hard_facts") or [])
    if not merged.get("next_step"):
        for field in ("in_progress", "not_done"):
            items = merged.get(field) or []
            if items:
                merged["next_step"] = _norm_text(items[0], limit=300)
                break
    if not merged.get("next_step"):
        merged["next_step"] = ("Continue the current user request using the recent "
                               "messages and the evidence already returned.")
    block = format_active_work(merged)
    body = _strip_active_work(raw_summary)
    budget = max(800, int(budget_chars or 8000))
    max_body = max(200, budget - len(block) - 2)
    if len(body) > max_body:
        body = body[:max(1, max_body - 1)].rstrip() + "…"
    finalized = block + ("\n\n" + body if body else "")
    return finalized, merged


def _tool_names_by_call_id(messages: Iterable[Dict[str, Any]]) -> Dict[str, str]:
    mapping: Dict[str, str] = {}
    for msg in messages or []:
        if not isinstance(msg, dict):
            continue
        for call in msg.get("tool_calls") or []:
            if not isinstance(call, dict):
                continue
            call_id = str(call.get("id") or "")
            fn = call.get("function") or {}
            name = str(fn.get("name") or "") if isinstance(fn, dict) else ""
            if call_id and name:
                mapping[call_id] = name
    return mapping


def _message_output_policy(msg: Dict[str, Any], call_names: Dict[str, str],
                           output_policies: Optional[Dict[str, str]]) -> str:
    if not isinstance(msg, dict) or str(msg.get("role") or "") != "tool":
        return "compact"
    if not output_policies:
        return "compact"
    call_id = str(msg.get("tool_call_id") or "")
    name = call_names.get(call_id, "")
    policy = str(output_policies.get(name) or "compact").strip().lower()
    return policy if policy in ("exact", "compact", "passthrough") else "compact"


def prune_text(text: str, *, threshold_chars: int = DEFAULT_PRUNE_THRESHOLD_CHARS,
               head_chars: int = DEFAULT_PRUNE_HEAD_CHARS,
               tail_chars: int = DEFAULT_PRUNE_TAIL_CHARS) -> Tuple[str, bool]:
    """Return a bounded text with a head/marker/tail replacement."""
    value = str(text or "")
    if len(value) <= max(64, int(threshold_chars)):
        return value, False
    head = max(16, int(head_chars))
    tail = max(0, int(tail_chars))
    if head + tail >= threshold_chars:
        tail = max(0, int(threshold_chars) - head - len(PRUNE_MARKER) - 16)
    out = value[:head] + PRUNE_MARKER + (value[-tail:] if tail else "")
    return out, True


def _shrink_json(node: Any, *, max_string: int = 2400, max_items: int = 24,
                 depth: int = 0) -> Any:
    if isinstance(node, str):
        if len(node) <= max_string:
            return node
        head = max(64, int(max_string * 0.72))
        tail = max(0, max_string - head - 32)
        return node[:head] + "…[middle pruned]…" + (node[-tail:] if tail else "")
    if depth > 6:
        return str(node)[:max_string]
    if isinstance(node, list):
        out = [_shrink_json(item, max_string=max_string, max_items=max_items, depth=depth + 1)
               for item in node[:max_items]]
        if len(node) > max_items:
            out.append({"truncated": True, "omitted_items": len(node) - max_items})
        return out
    if isinstance(node, dict):
        return {str(k): _shrink_json(v, max_string=max_string, max_items=max_items, depth=depth + 1)
                for k, v in node.items()}
    return node


def prune_tool_result(text: str, *, threshold_chars: int = DEFAULT_PRUNE_THRESHOLD_CHARS,
                      head_chars: int = DEFAULT_PRUNE_HEAD_CHARS,
                      tail_chars: int = DEFAULT_PRUNE_TAIL_CHARS) -> Tuple[str, bool]:
    """Prune an oversized tool result while keeping valid JSON when possible."""
    raw = str(text or "")
    if len(raw) <= max(64, int(threshold_chars)):
        return raw, False
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        return prune_text(raw, threshold_chars=threshold_chars,
                          head_chars=head_chars, tail_chars=tail_chars)
    if not isinstance(payload, dict):
        return prune_text(raw, threshold_chars=threshold_chars,
                          head_chars=head_chars, tail_chars=tail_chars)
    shrunk = _shrink_json(payload, max_string=max(400, min(2400, int(threshold_chars // 3))),
                          max_items=max(4, min(24, int(threshold_chars // 320))))
    limits = shrunk.get("limits")
    if isinstance(limits, dict):
        limits["truncated"] = True
        limits["middle_pruned"] = True
    else:
        shrunk["limits"] = {"truncated": True, "middle_pruned": True}
    notes = shrunk.get("notes")
    if isinstance(notes, list):
        notes.append("Oversized tool result was pruned during context compaction.")
    else:
        shrunk["notes"] = ["Oversized tool result was pruned during context compaction."]
    out = compact_json(shrunk)
    if len(out) <= threshold_chars:
        return out, True
    # If the envelope still exceeds the budget, fall back to a bounded text.
    return prune_text(out, threshold_chars=threshold_chars,
                      head_chars=head_chars, tail_chars=tail_chars)


def _tool_result_marker(record: Dict[str, Any]) -> str:
    ref = str(record.get("ref") or "")
    chars = int(record.get("chars") or 0)
    return ("[Earlier tool result saved at %s (%d chars). Call read_persisted_result("
            "ref='%s', offset=0, limit=12000) to read the full text.]" % (ref, chars, ref))


def micro_compact_tool_results(
    messages: List[Dict[str, Any]], *,
    meter: TokenMeter,
    tools: Optional[List[Dict[str, Any]]] = None,
    persist_result: Callable[[str, str], Optional[Dict[str, Any]]],
    keep_recent_results: int = DEFAULT_KEEP_RECENT_RESULTS,
    min_chars: int = DEFAULT_MICRO_MIN_CHARS,
    output_policies: Optional[Dict[str, str]] = None,
) -> Tuple[List[Dict[str, Any]], int, List[str]]:
    """Persist and stub older consumed tool results, keeping the newest verbatim.

    Tools whose ``output_policy`` is ``exact`` or ``passthrough`` are never
    stubbed.  Walks consumed tool messages until token pressure drops to
    ``DEFAULT_MICRO_TARGET_RATIO`` of the threshold.  If persistence fails the
    original body is kept, so evidence is never lost.
    """
    working = [dict(m) for m in (messages or []) if isinstance(m, dict)]
    call_names = _tool_names_by_call_id(working)
    protected_ids = {
        idx for idx, m in enumerate(working)
        if _message_output_policy(m, call_names, output_policies) in ("exact", "passthrough")
    }
    positions = [i for i, m in enumerate(working)
                 if str(m.get("role") or "") == "tool" and isinstance(m.get("content"), str)]
    consumed = positions[:-keep_recent_results] if keep_recent_results > 0 else positions
    target = max(1, int(meter.threshold_tokens * DEFAULT_MICRO_TARGET_RATIO))
    stubbed = 0
    refs: List[str] = []
    if not consumed:
        return working, 0, refs
    for idx in consumed:
        if idx in protected_ids:
            continue
        if estimate_messages_tokens(working, tools) <= target:
            break
        body = str(working[idx].get("content") or "")
        if len(body) <= max(1, int(min_chars)) or body.lstrip().startswith(ARTIFACT_MARKER_PREFIX):
            continue
        try:
            rec = persist_result(body, "tool_result")
        except Exception:
            rec = None
        if not isinstance(rec, dict) or not rec.get("ref"):
            continue
        working[idx] = {**working[idx], "content": _tool_result_marker(rec)}
        stubbed += 1
        refs.append(str(rec["ref"]))
    return working, stubbed, refs


DEFAULT_SNIP_TRIGGER_MESSAGES = 50
DEFAULT_SNIP_TARGET_MESSAGES = 30


def snip_compact_messages(messages: Iterable[Dict[str, Any]], *,
                          trigger_messages: int = DEFAULT_SNIP_TRIGGER_MESSAGES,
                          target_messages: int = DEFAULT_SNIP_TARGET_MESSAGES,
                          persist_result: Optional[Callable[[str, str], Any]] = None,
                          active_request: str = "") -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """Archive a middle span of long message histories into an artifact.

    Unlike token-pressure compaction this runs on message count alone: when the
    transcript grows past ``trigger_messages``, the middle span is persisted to
    the owner-scoped artifact store and replaced by one pointer message while
    the system/opening messages and the newest tail (including the current user
    request) stay verbatim.  Assistant tool-call messages are never separated
    from their tool results.  The archive is lossless (the full middle span is
    stored), so exact tool results remain recoverable via read_persisted_result.
    """
    working = [dict(m) for m in (messages or []) if isinstance(m, dict)]
    trigger = max(8, int(trigger_messages or DEFAULT_SNIP_TRIGGER_MESSAGES))
    target = max(6, min(trigger - 1, int(target_messages or DEFAULT_SNIP_TARGET_MESSAGES)))
    if len(working) <= trigger:
        return working, None
    if persist_result is None:
        return working, None

    def _has_tool_use(msg: Dict[str, Any]) -> bool:
        return bool(msg.get("tool_calls"))

    def _is_tool_result(msg: Dict[str, Any]) -> bool:
        return msg.get("role") == "tool"

    head_end = min(3, len(working))
    tail_start = max(head_end, len(working) - max(2, target - head_end - 1))
    # Do not cut after an assistant tool-call message before its tool results.
    while head_end < tail_start and _has_tool_use(working[head_end - 1]):
        head_end += 1
        while head_end < tail_start and _is_tool_result(working[head_end]):
            head_end += 1
    # Do not start the tail on an orphan tool result.
    while tail_start > head_end and _is_tool_result(working[tail_start]):
        tail_start -= 1
    if tail_start <= head_end:
        return working, None

    archived = working[head_end:tail_start]
    payload = json.dumps({"archived_messages": archived, "total_messages": len(working)},
                         ensure_ascii=False, default=str)
    try:
        record = persist_result(payload, "transcript_snip")
    except Exception:
        return working, None
    ref = str(record.get("ref") or "") if isinstance(record, dict) else ""
    if not ref:
        return working, None
    marker_text = (
        "[%d earlier messages were archived to %s to keep this conversation concise. "
        "Call read_persisted_result(ref='%s', offset=0, limit=12000) to inspect the archive.]"
        % (len(archived), ref, ref)
    )
    if active_request and not any(
            str(m.get("content") or "") == active_request for m in working[head_end:]):
        request_block = chr(10).join(("", "", "Current user request:", active_request))
        marker = {"role": "user", "content": marker_text + request_block}
    else:
        marker = {"role": "user", "content": marker_text}
    out = working[:head_end] + [marker] + working[tail_start:]
    return out, ref


def _message_unit(message: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [dict(message)] if isinstance(message, dict) else []


def _units(messages: Iterable[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    """Group messages into indivisible units (assistant + its tool results)."""
    units: List[List[Dict[str, Any]]] = []
    items = [dict(m) for m in (messages or []) if isinstance(m, dict)]
    i = 0
    while i < len(items):
        msg = items[i]
        role = str(msg.get("role") or "")
        if role == "system":
            units.append([msg])
            i += 1
            continue
        if role == "assistant" and isinstance(msg.get("tool_calls"), list) and msg["tool_calls"]:
            unit = [msg]
            i += 1
            while i < len(items) and str(items[i].get("role") or "") == "tool":
                unit.append(items[i])
                i += 1
            units.append(unit)
            continue
        units.append([msg])
        i += 1
    return units


def _turns(units: List[List[Dict[str, Any]]]) -> List[List[List[Dict[str, Any]]]]:
    """Group non-system units into turns that start at each ``user`` message.

    Each turn is a list of balanced units.  A leading assistant/tool unit with
    no preceding user message forms its own first turn.  The newest turn is
    always kept whole by :func:`compact_messages`.
    """
    turns: List[List[List[Dict[str, Any]]]] = []
    current: List[List[Dict[str, Any]]] = []
    for unit in units:
        role = str(unit[0].get("role") or "") if unit else ""
        if role == "user" and current:
            turns.append(current)
            current = [unit]
        else:
            current.append(unit)
    if current:
        turns.append(current)
    return turns


def _flatten(units: List[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for unit in units:
        out.extend(unit)
    return out


def _turns_tokens(turns: List[List[List[Dict[str, Any]]]],
                  tools: Optional[List[Dict[str, Any]]] = None) -> int:
    return estimate_messages_tokens(
        [m for turn in turns for unit in turn for m in unit], tools)


def _fallback_summary(messages: List[Dict[str, Any]], budget_chars: int = 4000) -> str:
    lines: List[str] = []
    for msg in messages:
        role = str(msg.get("role") or "user")
        content = msg.get("content")
        if not isinstance(content, str):
            if msg.get("tool_calls"):
                content = "tool calls: " + ", ".join(
                    str((c.get("function") or {}).get("name") or "?") for c in msg["tool_calls"])
            else:
                content = compact_json(content)
        checkpoint_match = _COMPACTED_SUMMARY_RE.search(content)
        if checkpoint_match:
            prior_body = _strip_active_work(checkpoint_match.group(1))
            prior_compact = " ".join(prior_body.split())
            if prior_compact:
                lines.append("[checkpoint] %s" % prior_compact[:800])
            continue
        if ACTIVE_WORK_START in content and CHECKPOINT_LEAD[:40] in content:
            continue
        picked: List[str] = []
        for raw_line in content.splitlines():
            line = raw_line.strip()
            if line and _KEY_RE.search(line):
                picked.append(line)
        if not picked:
            first = " ".join(content.strip().split())[:240]
            if first:
                picked.append(first)
        for line in picked[:3]:
            lines.append("[%s] %s" % (role, line[:300]))
    out = "Compressed history (deterministic fallback; earlier turns condensed):\n" + "\n".join(lines)
    if len(out) > budget_chars:
        out = out[:max(1, budget_chars - 1)] + "…"
    return out


def _call_llm_summarize(llm_summarize: Callable[..., Optional[str]],
                        older_messages: List[Dict[str, Any]],
                        active_work: Dict[str, Any]) -> Optional[str]:
    """Call ``llm_summarize``; pass active_work when the callback accepts it."""
    try:
        params = inspect.signature(llm_summarize).parameters
        accepts = "active_work" in params or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    except (TypeError, ValueError):
        accepts = False
    if accepts:
        return llm_summarize(older_messages, active_work=active_work)
    return llm_summarize(older_messages)


def _empty_result(original: List[Dict[str, Any]], before_tokens: int, *,
                  compacted: bool = False, pruned: int = 0,
                  method: str = "none", summary: str = "",
                  summarized: int = 0, micro_stubbed: int = 0,
                  micro_refs: Optional[List[str]] = None,
                  transcript_ref: Optional[str] = None,
                  active_work: Optional[Dict[str, Any]] = None,
                  active_work_ref: Optional[str] = None,
                  protected_tools: int = 0,
                  turn_count: int = 0, kept_turns: int = 0,
                  summarized_turns: int = 0, recent_tokens: int = 0,
                  recent_budget_tokens: int = 0) -> Dict[str, Any]:
    return {
        "messages": original, "compacted": compacted, "pruned_tools": pruned,
        "before_tokens": before_tokens,
        "after_tokens": estimate_messages_tokens(original),
        "method": method, "summary": summary, "summarized_messages": summarized,
        "system_messages": sum(1 for m in original if m.get("role") == "system"),
        "micro_stubbed": micro_stubbed, "micro_refs": list(micro_refs or []),
        "transcript_ref": transcript_ref,
        "active_work": active_work,
        "active_work_ref": active_work_ref,
        "protected_tools": protected_tools,
        "turn_count": turn_count, "kept_turns": kept_turns,
        "summarized_turns": summarized_turns,
        "recent_tokens": recent_tokens,
        "recent_budget_tokens": recent_budget_tokens,
    }


def compact_messages(
    messages: List[Dict[str, Any]], *,
    meter: Optional[TokenMeter] = None,
    tools: Optional[List[Dict[str, Any]]] = None,
    llm_summarize: Optional[Callable[..., Optional[str]]] = None,
    force: bool = False,
    prune_threshold_chars: int = DEFAULT_PRUNE_THRESHOLD_CHARS,
    head_chars: int = DEFAULT_PRUNE_HEAD_CHARS,
    tail_chars: int = DEFAULT_PRUNE_TAIL_CHARS,
    persist_result: Optional[Callable[[str, str], Optional[Dict[str, Any]]]] = None,
    keep_recent_results: int = DEFAULT_KEEP_RECENT_RESULTS,
    micro_min_chars: int = DEFAULT_MICRO_MIN_CHARS,
    output_policies: Optional[Dict[str, str]] = None,
    active_work: Optional[Dict[str, Any]] = None,
    original_request: str = "",
    tail_budget_ratio: float = DEFAULT_TAIL_BUDGET_RATIO,
) -> Dict[str, Any]:
    """Prune tool results and compact the oldest turns when over pressure.

    When ``persist_result`` is supplied, older consumed tool results are first
    persisted as artifacts and replaced by short ``art_...`` markers (the model
    can page them back via ``read_persisted_result``); the newest
    ``keep_recent_results`` compactable tool messages stay verbatim.  Tools with
    ``output_policy`` ``exact`` or ``passthrough`` are never stubbed or pruned.
    If pressure remains, oversized compactable bodies fall back to head/tail
    pruning, then the oldest complete turns are summarized until the kept tail
    fits within ``retain_tokens * tail_budget_ratio``; the newest turn is always
    kept unconditionally.  Every summary starts with a deterministic
    ``<active-work>`` block and verbatim hard facts extracted from the full
    conversation.  The full transcript of summarized history is also persisted
    and referenced from the checkpoint.

    Returns ``{"messages": [...], "compacted": bool, ...}``.  The original list
    is not mutated.  System messages are preserved; assistant/tool-call pairs
    are kept together.
    """
    meter = meter or TokenMeter.from_env()
    original = [dict(m) for m in (messages or []) if isinstance(m, dict)]
    before_tokens = estimate_messages_tokens(original, tools)
    if not force and before_tokens <= meter.threshold_tokens:
        return _empty_result(original, before_tokens)

    call_names = _tool_names_by_call_id(original)
    protected_positions = {
        idx for idx, m in enumerate(original)
        if _message_output_policy(m, call_names, output_policies) in ("exact", "passthrough")
    }
    working: List[Dict[str, Any]] = []
    pruned_count = 0
    micro_stubbed = 0
    micro_refs: List[str] = []
    if persist_result is not None:
        working, micro_stubbed, micro_refs = micro_compact_tool_results(
            original, meter=meter, tools=tools, persist_result=persist_result,
            keep_recent_results=keep_recent_results, min_chars=micro_min_chars,
            output_policies=output_policies)
        pruned_count = micro_stubbed
        micro_tokens = estimate_messages_tokens(working, tools)
        if not force and micro_tokens <= meter.threshold_tokens:
            result = _empty_result(
                working, before_tokens, compacted=micro_stubbed > 0,
                pruned=pruned_count, method="micro" if micro_stubbed else "none",
                micro_stubbed=micro_stubbed, micro_refs=micro_refs,
                protected_tools=len(protected_positions))
            return result
    else:
        working = [dict(m) for m in original]
        # Indices stay aligned with ``original`` before any list edits.
    # Remaining oversized compactable tool bodies (e.g. the newest kept
    # results) fall back to deterministic head/tail pruning.  Exact and
    # passthrough tools are deliberately skipped.
    working_call_names = call_names
    working_protected = set(protected_positions)
    for idx, item in enumerate(working):
        if str(item.get("role") or "") != "tool" or not isinstance(item.get("content"), str):
            continue
        if idx in working_protected or _message_output_policy(
                item, working_call_names, output_policies) in ("exact", "passthrough"):
            continue
        pruned, changed = prune_tool_result(
            item["content"], threshold_chars=prune_threshold_chars,
            head_chars=head_chars, tail_chars=tail_chars)
        if changed:
            item["content"] = pruned
            pruned_count += 1
    pruned_tokens = estimate_messages_tokens(working, tools)
    should = force or before_tokens > meter.threshold_tokens or pruned_tokens > meter.threshold_tokens
    if not should:
        return _empty_result(
            working, before_tokens, compacted=False, pruned=pruned_count,
            method="none", micro_stubbed=micro_stubbed, micro_refs=micro_refs,
            protected_tools=len(protected_positions))

    units = _units(working)
    system_units = [u for u in units if u and u[0].get("role") == "system"]
    other_units = [u for u in units if not (u and u[0].get("role") == "system")]
    turns = _turns(other_units)
    if not turns:
        return _empty_result(
            working, before_tokens, compacted=micro_stubbed > 0 or pruned_count > 0,
            pruned=pruned_count,
            method="micro" if micro_stubbed else ("prune" if pruned_count else "none"),
            micro_stubbed=micro_stubbed, micro_refs=micro_refs,
            protected_tools=len(protected_positions),
            turn_count=len(turns), kept_turns=len(turns),
            summarized_turns=0, recent_tokens=pruned_tokens,
            recent_budget_tokens=int(meter.retain_tokens * max(0.1, min(1.0, tail_budget_ratio))))

    # Keep the newest turn unconditionally when it fits; add older whole turns
    # only while their token estimate stays within retain_tokens * 0.8 (20%
    # headroom for the active-work block and summary).  If the newest turn
    # itself exceeds the budget (long agentic tool loop), keep its newest
    # balanced units up to the budget and summarize its oldest units too.
    ratio = max(0.1, min(1.0, float(tail_budget_ratio or DEFAULT_TAIL_BUDGET_RATIO)))
    recent_budget = max(1, int(meter.retain_tokens * ratio))
    newest_tokens = _turns_tokens([turns[-1]])
    recent_turns: List[List[List[Dict[str, Any]]]] = []
    recent_units: List[List[Dict[str, Any]]] = []
    older_units: List[List[Dict[str, Any]]] = []
    older_turns: List[List[List[Dict[str, Any]]]] = []
    kept_turns = 0
    summarized_turns = 0
    if newest_tokens > recent_budget:
        tail_units: List[List[Dict[str, Any]]] = []
        tail_tokens = 0
        for unit in reversed(turns[-1]):
            unit_tokens = estimate_messages_tokens(_flatten([unit]))
            if tail_units and tail_tokens + unit_tokens > recent_budget:
                break
            tail_units.insert(0, unit)
            tail_tokens += unit_tokens
        if not tail_units:
            tail_units = [turns[-1][-1]]
        kept_from_newest = len(tail_units)
        older_units = [unit for turn in turns[:-1] for unit in turn] + \
            turns[-1][:len(turns[-1]) - kept_from_newest]
        recent_units = tail_units
        recent_tokens = estimate_messages_tokens(_flatten(recent_units))
        kept_turns = 1
        summarized_turns = max(1, len(turns) - 1) if older_units else 0
    else:
        recent_turns = [turns[-1]]
        recent_tokens = newest_tokens
        for turn in reversed(turns[:-1]):
            turn_tokens = _turns_tokens([turn])
            if recent_tokens + turn_tokens > recent_budget:
                break
            recent_turns.insert(0, turn)
            recent_tokens += turn_tokens
        older_turns = turns[:max(0, len(turns) - len(recent_turns))]
        if len(recent_turns) >= len(turns) and force and len(turns) > 1:
            # Provider confirmed an overflow: move the oldest turn into the
            # checkpoint even if the recent tail would otherwise fit.
            older_turns = [turns[0]]
            recent_turns = turns[1:]
        recent_units = [unit for turn in recent_turns for unit in turn]
        older_units = [unit for turn in older_turns for unit in turn]
        recent_tokens = estimate_messages_tokens(_flatten(recent_units))
        kept_turns = len(recent_turns)
        summarized_turns = len(older_turns)
        if not older_units and force and len(recent_units) > 1:
            # Single long turn with a provider-confirmed overflow: summarize
            # its oldest balanced unit while keeping the newest tail.
            older_units = [recent_units[0]]
            recent_units = recent_units[1:]
            recent_tokens = estimate_messages_tokens(_flatten(recent_units))
            kept_turns = max(1, kept_turns)
            summarized_turns = max(1, summarized_turns)
    if not older_units:
        return _empty_result(
            working, before_tokens, compacted=micro_stubbed > 0 or pruned_count > 0,
            pruned=pruned_count,
            method="micro" if micro_stubbed else ("prune" if pruned_count else "none"),
            micro_stubbed=micro_stubbed, micro_refs=micro_refs,
            protected_tools=len(protected_positions),
            turn_count=len(turns), kept_turns=kept_turns,
            summarized_turns=0, recent_tokens=recent_tokens,
            recent_budget_tokens=recent_budget)

    older_messages = _flatten(older_units)
    prior_checkpoint = _prior_checkpoint_text(original)
    prior_summary = ""
    if prior_checkpoint:
        match = _COMPACTED_SUMMARY_RE.search(prior_checkpoint)
        prior_summary = match.group(1) if match else prior_checkpoint
    active_state = build_active_work(
        original, prior_summary=prior_summary, active_work=active_work,
        original_request=original_request)

    summary_budget = max(1200, min(8000, meter.retain_tokens))
    raw_summary = ""
    method = "fallback"
    if llm_summarize is not None:
        try:
            candidate = _call_llm_summarize(llm_summarize, older_messages, active_state)
            if isinstance(candidate, str) and candidate.strip():
                raw_summary = candidate.strip()
                method = "llm"
        except Exception:
            raw_summary = ""
    if not raw_summary:
        raw_summary = _fallback_summary(older_messages, budget_chars=summary_budget)
    summary, active_state = ensure_active_work(
        raw_summary, active_state, prior_summary=prior_summary,
        messages=original, original_request=original_request,
        budget_chars=summary_budget)

    transcript_ref = None
    active_work_ref = None
    if persist_result is not None:
        try:
            transcript = json.dumps({"messages": original}, ensure_ascii=False, default=str)
            rec = persist_result(transcript, "transcript")
            if isinstance(rec, dict) and rec.get("ref"):
                transcript_ref = str(rec["ref"])
        except Exception:
            transcript_ref = None
        try:
            rec_aw = persist_result(compact_json(active_state), "active_work")
            if isinstance(rec_aw, dict) and rec_aw.get("ref"):
                active_work_ref = str(rec_aw["ref"])
        except Exception:
            active_work_ref = None

    checkpoint_text = (CHECKPOINT_LEAD + "\n\n<compacted-summary>\n" + summary
                       + "\n</compacted-summary>")
    if transcript_ref:
        checkpoint_text += ("\n\n<transcript-ref>%s</transcript-ref>\n"
                            "Full transcript of the compacted history is saved at %s; read it "
                            "with read_persisted_result(ref='%s')."
                            % (transcript_ref, transcript_ref, transcript_ref))
    if active_work_ref:
        checkpoint_text += ("\n\n<active-work-ref>%s</active-work-ref>" % active_work_ref)
    checkpoint = {"role": "user", "content": checkpoint_text}
    compacted_messages = _flatten(system_units) + [checkpoint] + _flatten(recent_units)
    after_tokens = estimate_messages_tokens(compacted_messages, tools)
    result = _empty_result(
        compacted_messages, before_tokens, compacted=True, pruned=pruned_count,
        method=method, summary=summary, summarized=len(older_messages),
        micro_stubbed=micro_stubbed, micro_refs=micro_refs,
        transcript_ref=transcript_ref, active_work=active_state,
        active_work_ref=active_work_ref, protected_tools=len(protected_positions),
        turn_count=len(turns), kept_turns=kept_turns,
        summarized_turns=summarized_turns, recent_tokens=recent_tokens,
        recent_budget_tokens=recent_budget)
    result["messages"] = compacted_messages
    result["after_tokens"] = after_tokens
    result["system_messages"] = len(system_units)
    return result
