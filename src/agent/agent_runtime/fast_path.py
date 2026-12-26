# -*- coding: utf-8 -*-
"""Deterministic single-entity fast paths and module cards for PVDP.

These paths run one (or at most two) read-only tools without an LLM call,
returning the same evidence/citation/verification envelope as the Agent so
clients can render module cards consistently.  They never execute mutating
tools and never fabricate data outside tool payloads.
"""
from __future__ import annotations

import json
import re
import time
import uuid
from typing import Any, Dict, List, Optional

from .agent_loop import _build_display, _tool_evidence, verify_answer
from .citations import CitationRegistry
from .registry import CallContext

FAST_PATH_KINDS: Dict[str, Dict[str, Any]] = {
    "virus_profile": {
        "tool": "virus_profile",
        "title": "Virus profile",
        "description": "One-call virus identity/taxonomy/hosts/vectors/primers/structures overview.",
        "requires": "virus name, acronym, or ICTV species name",
    },
    "sequence": {
        "tool": "get_sequence",
        "title": "Sequence lookup",
        "description": "Fetch FASTA/GenBank residues for one or more accessions.",
        "requires": "one or more accessions (e.g. NC_013413.1)",
    },
    "primers": {
        "tool": "search_primers",
        "title": "Primer catalog",
        "description": "Search in-silico diagnostic primer designs.",
        "requires": "virus name or exact filter query",
    },
    "structures": {
        "tool": "get_structures",
        "title": "Protein structures",
        "description": "Structure record count and sample proteins for a virus.",
        "requires": "virus name",
    },
    "literature": {
        "tool": "literature_fulltext",
        "title": "Literature search",
        "description": "Curated literature full-text extracts, with RAG fallback.",
        "requires": "topic, virus, or keyword query",
    },
    "control": {
        "tool": "get_control_measures",
        "title": "Control & detection",
        "description": "PVDB-M management, quarantine and detection records.",
        "requires": "virus or topic query",
    },
}

_ACCESSION_RE = re.compile(r"\b[A-Z]{1,4}_?\d{5,}(?:\.\d{1,2})?\b")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _is_zh(text: str) -> bool:
    return bool(_CJK_RE.search(str(text or "")))


def _as_dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _rows(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    data = _as_dict(payload.get("data"))
    for key in ("data", "results", "rows", "items", "records", "sequences"):
        val = data.get(key)
        if isinstance(val, list):
            return [r for r in val if isinstance(r, dict)]
    return []


def _total(payload: Dict[str, Any]) -> Optional[int]:
    data = _as_dict(payload.get("data"))
    meta = _as_dict(data.get("meta"))
    for val in (meta.get("total"), data.get("total"), meta.get("returned"), len(_rows(payload))):
        if isinstance(val, int) and not isinstance(val, bool):
            return val
    return None


def _snapshot(payload: Dict[str, Any]) -> str:
    prov = _as_dict(payload.get("provenance"))
    snap = _as_dict(prov.get("snapshot"))
    return str(snap.get("checked_on") or "")


def _summarize(kind: str, query: str, payload: Dict[str, Any]) -> str:
    zh = _is_zh(query)
    data = _as_dict(payload.get("data"))
    snap = _snapshot(payload)
    suffix_zh = (" 快照：%s。" % snap) if snap else ""
    suffix_en = (" Snapshot: %s." % snap) if snap else ""
    if kind == "virus_profile":
        name = str(data.get("canonical") or data.get("ictv_species") or query)
        ictv = str(data.get("ictv_species") or "")
        sections = _as_dict(data.get("sections"))
        bits = []
        for key in ("taxonomy", "hosts", "vectors", "primers", "structures", "compounds", "papers", "knowledge"):
            sec = sections.get(key)
            if isinstance(sec, dict):
                n = None
                for k in ("records", "count", "total", "num_hosts", "pairs", "triplets", "mentions", "hits"):
                    if isinstance(sec.get(k), int):
                        n = sec[k]
                        break
                bits.append("%s%s" % (key, ("(%s)" % n) if n is not None else ""))
        if zh:
            return "病毒档案：%s%s。%s%s" % (
                name, ("（ICTV：%s）" % ictv) if ictv and ictv != name else "",
                ("模块：" + "、".join(bits) + "。") if bits else "", suffix_zh)
        return "Virus profile: %s%s. %s%s" % (
            name, (" (ICTV: %s)" % ictv) if ictv and ictv != name else "",
            ("Sections: " + ", ".join(bits) + ". ") if bits else "", suffix_en)
    if kind == "sequence":
        rows = _rows(payload)
        fasta = data.get("fasta") if isinstance(data.get("fasta"), str) else ""
        count = fasta.count(">") if fasta else len(rows)
        if zh:
            return "序列检索返回 %d 条记录（FASTA）。%s" % (count, suffix_zh)
        return "Sequence lookup returned %d record(s) (FASTA).%s" % (count, suffix_en)
    if kind == "primers":
        total = _total(payload)
        rows = _rows(payload)
        examples = []
        for row in rows[:3]:
            label = " / ".join(str(row.get(k) or "") for k in ("Species", "Type", "Segment") if row.get(k))
            if label:
                examples.append(label)
        if zh:
            return "引物目录匹配 %s 条记录（计算设计，非湿实验验证）。%s%s" % (
                total if total is not None else len(rows),
                ("示例：" + "；".join(examples) + "。") if examples else "", suffix_zh)
        return "Primer catalog matched %s record(s) (computational designs, not wet-lab validated). %s%s" % (
            total if total is not None else len(rows),
            ("Examples: " + "; ".join(examples) + ". ") if examples else "", suffix_en)
    if kind == "structures":
        summary = _as_dict(data.get("summary"))
        un = _as_dict(summary.get("uniprot"))
        sidx = _as_dict(summary.get("structure_index"))
        sc = _as_dict(sidx.get("counts"))
        cov = summary.get("coverage") if isinstance(summary.get("coverage"), list) else []
        records = summary.get("profile_structure_records", data.get("records"))
        total = records if isinstance(records, int) and not isinstance(records, bool) else _total(payload)
        pdb_rows = un.get("pdb_protein_rows")
        pdb_ids = un.get("pdb_ids") if isinstance(un.get("pdb_ids"), list) else []
        idx_line_zh = ""
        idx_line_en = ""
        if sc.get("total") is not None:
            idx_line_zh = "结构索引（structures_index.tsv）计数：PDB %s、AFDB %s、RVPSD %s，合计 %s。" % (
                sc.get("pdb", 0), sc.get("afdb", 0), sc.get("rvpsd", 0), sc.get("total", 0))
            idx_line_en = "Structure index (structures_index.tsv): PDB %s, AFDB %s, RVPSD %s, total %s. " % (
                sc.get("pdb", 0), sc.get("afdb", 0), sc.get("rvpsd", 0), sc.get("total", 0))
        if zh:
            extra = "；实验 PDB 蛋白 %s 条 / PDB 编号 %d 个" % (pdb_rows if pdb_rows is not None else 0, len(pdb_ids)) if (pdb_rows is not None or pdb_ids) else ""
            return "%s结构记录 %s 条%s（预测/同源模型与实验结构分开统计）。%s" % (
                idx_line_zh, total if total is not None else len(_rows(payload)), extra, suffix_zh)
        extra = "; experimental PDB proteins %s / PDB IDs %d" % (pdb_rows if pdb_rows is not None else 0, len(pdb_ids)) if (pdb_rows is not None or pdb_ids) else ""
        return "%sStructure records: %s%s (experimental and predicted models are reported separately).%s" % (
            idx_line_en, total if total is not None else len(_rows(payload)), extra, suffix_en)
    if kind == "literature":
        rows = _rows(payload)
        total = _total(payload)
        titles = []
        for row in rows[:3]:
            title = str(row.get("title") or row.get("Title") or "").strip()
            if title:
                titles.append(title[:140])
        if zh:
            return "文献检索返回 %s 条结果。%s%s" % (
                total if total is not None else len(rows),
                ("示例：" + "；".join(titles) + "。") if titles else "", suffix_zh)
        return "Literature search returned %s result(s). %s%s" % (
            total if total is not None else len(rows),
            ("Examples: " + "; ".join(titles) + ". ") if titles else "", suffix_en)
    if kind == "control":
        rows = _rows(payload)
        total = _total(payload)
        cats = []
        for row in rows[:20]:
            cat = str(row.get("category") or row.get("Category") or "").strip()
            if cat and cat not in cats:
                cats.append(cat)
        if zh:
            return "防控/检测记录 %s 条%s。%s" % (
                total if total is not None else len(rows),
                ("，类别：" + "、".join(cats[:5])) if cats else "", suffix_zh)
        return "Control/detection records: %s%s.%s" % (
            total if total is not None else len(rows),
            (" (categories: " + ", ".join(cats[:5]) + ")") if cats else "", suffix_en)
    return ""


def _call_tool(registry: Any, name: str, args: Dict[str, Any], token_id: str = "") -> Dict[str, Any]:
    ctx = CallContext(token_id=token_id, snapshot=None)
    text, is_error = registry.call(name, args, ctx)
    try:
        payload = json.loads(text)
    except (TypeError, ValueError):
        payload = None
    return {"tool": name, "args": args, "text": text, "is_error": bool(is_error),
            "payload": payload if isinstance(payload, dict) else {}}


def run_fast_path(registry: Any, kind: str, query: str, *, token_id: str = "",
                  trace_id: Optional[str] = None, request_id: Optional[str] = None) -> Dict[str, Any]:
    kind = str(kind or "").strip().lower()
    query = str(query or "").strip()
    trace_id = trace_id or uuid.uuid4().hex[:20]
    request_id = request_id or uuid.uuid4().hex[:16]
    if kind not in FAST_PATH_KINDS:
        raise ValueError("unknown fast-path kind: %s" % kind)
    if not query:
        raise ValueError("query is required")
    spec = FAST_PATH_KINDS[kind]
    tool_name = spec["tool"]
    args: Dict[str, Any] = {}
    calls: List[Dict[str, Any]] = []
    if kind == "virus_profile":
        args = {"name": query[:200]}
    elif kind == "sequence":
        accessions = list(dict.fromkeys(_ACCESSION_RE.findall(query.upper())))
        if not accessions:
            raise ValueError("sequence fast path requires at least one accession (e.g. NC_013413.1)")
        args = {"accessions": ",".join(accessions[:20]), "format": "fasta"}
    elif kind == "primers":
        args = {"q": query[:200], "page_size": 10}
    elif kind == "structures":
        args = {"name": query[:200]}
    elif kind == "literature":
        args = {"query": query[:1000], "limit": 4}
    elif kind == "control":
        args = {"q": query[:200], "page_size": 20}

    started = time.perf_counter()
    first = _call_tool(registry, tool_name, args, token_id)
    calls.append(first)
    if kind == "literature":
        first_rows = _rows(first["payload"])
        if first["is_error"] or not first_rows:
            # Deterministic fallback to the RAG passage search (read-only).
            fallback = _call_tool(registry, "knowledge_search",
                                  {"query": query[:1000], "limit": 6}, token_id)
            calls.append(fallback)
            if not fallback["is_error"] and _rows(fallback["payload"]):
                first = fallback
                tool_name = "knowledge_search"
    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 1)

    payload = first["payload"] or {}
    answer = _summarize(kind, query, payload) if not first["is_error"] else (
        "Fast lookup failed: %s" % (
            _as_dict(payload.get("error")).get("message") or first["text"][:240]))
    if first["is_error"]:
        answer = ("快速查询失败：" if _is_zh(query) else "Fast lookup failed: ") + (
            str(_as_dict(payload.get("error")).get("message") or first["text"][:240]))

    registry_cites = CitationRegistry()
    for call in calls:
        if not call["is_error"] and call["payload"]:
            registry_cites.ingest_tool_result(call["tool"], call["payload"])
    citations = registry_cites.to_list()
    steps: List[Dict[str, Any]] = []
    observed: List[Dict[str, Any]] = []
    for idx, call in enumerate(calls, 1):
        text = call["text"]
        display = _build_display(call["tool"], text)
        if kind == "sequence" and not call["is_error"]:
            call_data = _as_dict((call["payload"] or {}).get("data"))
            fasta = call_data.get("fasta") if isinstance(call_data.get("fasta"), str) else ""
            if fasta:
                display = {"type": "sequence", "format": "fasta",
                           "records": fasta.count(">"), "fasta": fasta[:2000],
                           "snapshot": _snapshot(call["payload"] or {})}
        steps.append({
            "step": idx, "tool": call["tool"], "args_keys": sorted(call["args"].keys()),
            "is_error": call["is_error"], "result_preview": text[:400],
            "result_chars": len(text), "evidence": _tool_evidence(text),
            "display": display,
        })
        observed.append({
            "tool": call["tool"], "arguments": call["args"],
            "payload": call["payload"], "text": text, "is_error": call["is_error"],
        })
    verification = verify_answer(query, answer, steps, observed, citations=citations)
    data0 = _as_dict((first["payload"] or {}).get("data"))
    corpus_version = str(data0.get("corpus_version") or "")
    index_build_time = str(data0.get("index_build_time") or "")
    answer_status = ("verified" if verification.get("status") == "passed"
                     else ("warning" if verification.get("status") == "warning" else "unverified"))
    return {
        "ok": True,
        "kind": kind,
        "answer": answer,
        "answer_mode": "fast_path",
        "mode": "fast",
        "steps": steps,
        "presentation": [{"step": s["step"], "tool": s["tool"], **s.get("display", {})}
                         for s in steps if s.get("display")],
        "evidence": [{"step": s["step"], "tool": s["tool"], **s.get("evidence", {})}
                     for s in steps if s.get("evidence")],
        "citations": citations,
        "citation_map": list(data0.get("citation_map") or []) if isinstance(data0.get("citation_map"), list) else [],
        "retrieval_trace": [
            {"step": idx, "tool": call["tool"], "is_error": call["is_error"],
             "elapsed_ms": elapsed_ms if idx == len(calls) else None}
            for idx, call in enumerate(calls, 1)
        ],
        "corpus_version": corpus_version,
        "index_build_time": index_build_time,
        "trace_id": trace_id,
        "request_id": request_id,
        "answer_status": answer_status,
        "claims": verification.get("claims") or [],
        "conflicts": verification.get("conflicts") or [],
        "verification": verification,
        "token_usage": {},
        "tool_calls": len(steps),
        "tool_errors": sum(1 for s in steps if s.get("is_error")),
        "elapsed_seconds": round(elapsed_ms / 1000.0, 3),
        "stopped": "final",
        "model": None,
    }
