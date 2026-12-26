# -*- coding: utf-8 -*-
"""Tool presentation/evidence helpers extracted from the agent loop.

These helpers are pure projections over a tool result envelope: they never
execute tools or mutate model state, so they can be reused by live rendering,
session replay and offline tests.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List

from .envelope import compact_json


def _short_value(value: Any, limit: int = 120) -> Any:
    if value is None or isinstance(value, (int, float, bool)):
        return value
    if isinstance(value, str):
        text = value
    else:
        try:
            text = json.dumps(value, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            text = str(value)
    return text if len(text) <= limit else text[:max(1, limit - 1)] + "…"


def summarize_call_arguments(args: Any, *, max_fields: int = 8, limit: int = 120) -> Dict[str, Any]:
    """Return a bounded, UI-safe summary of a pending tool call's arguments.

    Long strings (FASTA, file contents) are shortened to ``<head>… (N chars)``
    so confirmation cards can show the parameters without dumping payloads.
    """
    if not isinstance(args, dict):
        return {}
    out: Dict[str, Any] = {}
    for key in sorted(args.keys(), key=str)[:max_fields]:
        value = args[key]
        if isinstance(value, str):
            out[str(key)] = (value if len(value) <= limit
                             else value[:limit] + "… (%d chars)" % len(value))
        elif isinstance(value, (int, float, bool)) or value is None:
            out[str(key)] = value
        else:
            out[str(key)] = _short_value(value, limit)
    return out


def _build_display(tool_name: str, text: str) -> Dict[str, Any]:
    """Build a compact presentation descriptor for UI cards/tables.

    Tables have bounded previews (100 rows / 40 KB); the full payload
    remains in the envelope text sent to the model.  Never raises.
    """
    try:
        payload = json.loads(text)
    except (TypeError, ValueError):
        return {"type": "raw", "preview": str(text or "")[:240]}
    if not isinstance(payload, dict):
        return {"type": "raw", "preview": str(text or "")[:240]}
    err = payload.get("error")
    if isinstance(err, dict):
        code = str(err.get("code") or "error")
        if code == "confirmation_required":
            return {"type": "confirmation", "code": code,
                    "message": _short_value(err.get("message"), 240)}
        card = {"type": "error", "code": code,
                "message": _short_value(err.get("message"), 240)}
        if err.get("next_steps"):
            card["next_steps"] = _short_value(err.get("next_steps"), 300)
        return card
    prov = payload.get("provenance")
    snap = None
    if isinstance(prov, dict):
        snap = (prov.get("snapshot") or {}).get("checked_on")
    common = {"snapshot": snap} if snap else {}
    data = payload.get("data")
    if isinstance(data, dict) and isinstance(data.get("identity"), dict):
        common["identity"] = data["identity"]
    if tool_name in ("pvdp_dictionary", "pvdp_output_guide", "pvdp_dashboard") and isinstance(data, dict):
        hints = data.get("meta") or {}
        common["reference"] = {k: hints[k] for k in ("chart", "record_count", "group_sum", "generated_at",
                                                    "help_url", "kind", "tool_name", "full_counts", "recipe",
                                                    "shared", "left_only", "right_only") if k in hints}
    if tool_name.startswith("seqkit_") and isinstance(data, dict) and isinstance(data.get("metrics"), dict):
        return {"type": "file_summary", "metrics": data["metrics"], "attachment": data.get("attachment")}
    if isinstance(data, dict):
        local_req = data.get("local_tool_request")
        if isinstance(local_req, dict) and local_req.get("tool"):
            return {
                "type": "local_tool",
                "tool": str(local_req.get("tool") or ""),
                "tool_name": str(local_req.get("tool_name") or local_req.get("tool") or ""),
                "title": str(local_req.get("title") or local_req.get("tool") or ""),
                "launch_url": str(local_req.get("launch_url") or ""),
                "workbench_url": str(local_req.get("workbench_url") or "/local-workbench.html"),
                "inputs": list(local_req.get("inputs") or []),
                "params": local_req.get("params") if isinstance(local_req.get("params"), dict) else {},
                "task_scope": str(local_req.get("task_scope") or "local-browser"),
                "status": str(data.get("status") or "awaiting_browser_execution"),
                "message": str(local_req.get("message") or data.get("message") or ""),
                **common,
            }
        meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
        rows = data.get("data") if isinstance(data.get("data"), list) else None
        if rows is not None:
            # Keep table metadata bounded for restored turns; previews are never full exports.
            cols = []
            preview = []
            clipped = False
            used = 0
            literature = tool_name.startswith(("pubmed_", "openalex_", "arxiv_", "crossref_", "europepmc_", "ols_"))
            limit = 700 if literature or tool_name in ('pvdp_output_guide','pvdp_visual_evidence') or meta.get('dataset') in ('gallery.photos','symptoms.table','literature.papers','literature.curated') else 120
            common['page'] = meta.get('page')
            common['pages'] = meta.get('pages')
            if meta.get('matched_label'):
                common['matched_label'] = meta['matched_label']
            for row in rows[:100]:
                if not isinstance(row, dict):
                    clipped = True
                    continue
                priority = {'gallery.photos': ('thumb','full','caption','page','photographer','source','photo_id','virus','hosts','symptoms_std','code'),
                            'symptoms.table': ('virus','source','entry','evidence_grade','verify_status','host_cn','host_latin','symptoms_std','parts_std'),
                            'literature.papers': ('title','journal','year','pmid','doi','first_author','abstract'),
                            'literature.curated': ('title','journal','year','pmid','doi','abstract','first_author')}.get(meta.get('dataset'),())
                for key in [k for k in priority if k in row]+list(row):
                    if key in cols:
                        continue
                    if len(cols) >= 12 or len(key) > 100:
                        clipped = True
                        continue
                    cols.append(key)
                cells = {c: _short_value(row.get(c), limit) for c in cols}
                clipped |= any(isinstance(v, str) and v.endswith("…") for v in cells.values())
                used += len(json.dumps(cells, ensure_ascii=False).encode("utf-8"))
                if used > 40000:
                    break
                preview.append(cells)
            total = meta.get("total")
            if total is None:
                total = meta.get("total_groups")
            notes = list(meta.get("notes") or payload.get("notes") or [])[:3]
            return {"type": "table", "dataset": meta.get("dataset") or tool_name,
                    "total": total, "returned": meta.get("returned", len(rows)),
                    "columns": cols, "rows": preview, "notes": notes,
                    "source": str((prov or {}).get("source") or "")[:100] if isinstance(prov, dict) else "",
                    "retrieved_at": prov.get("retrieved_at") if isinstance(prov, dict) else None,
                    "preview_limited": clipped or len(preview) < len(rows) or bool((payload.get("limits") or {}).get("truncated")),
                    **common}
        if tool_name == "get_structures" and isinstance(data.get("summary"), dict):
            return {"type": "structure_summary",
                    "name": str(data.get("canonical") or data.get("ictv_species")
                                or data.get("query") or "structures"),
                    "summary": data.get("summary"),
                    **common}
        if "canonical" in data or "sections" in data:
            sections = data.get("sections") if isinstance(data.get("sections"), dict) else {}
            counts: Dict[str, Any] = {}
            for key, val in sections.items():
                n = None
                if isinstance(val, dict):
                    for k in ("records", "count", "total", "n", "n_records",
                              "num_hosts", "pairs", "triplets", "mentions", "hits"):
                        if isinstance(val.get(k), (int, float)):
                            n = val[k]
                            break
                    if n is None and isinstance(val.get("samples"), list):
                        n = len(val["samples"])
                    if n is None and isinstance(val.get("items"), list):
                        n = len(val["items"])
                elif isinstance(val, list):
                    n = len(val)
                if n is not None:
                    counts[str(key)] = n
            cov = data.get("coverage") if isinstance(data.get("coverage"), dict) else {}
            return {"type": "profile",
                    "name": str(data.get("canonical") or data.get("ictv_species") or tool_name),
                    "sections": counts,
                    "coverage": {str(k): _short_value(v, 60) for k, v in list(cov.items())[:10]},
                    **common}
        if tool_name == "build_ncbi_submission" and (data.get("package_id") or data.get("batch_id")):
            return {"type": "submission",
                    "mode": data.get("mode") or "",
                    "package_id": data.get("package_id") or "",
                    "batch_id": data.get("batch_id") or "",
                    "n_packages": data.get("n_packages"),
                    "counts": data.get("counts") if isinstance(data.get("counts"), dict) else {},
                    "table2asn": data.get("table2asn"),
                    "warnings_count": len(data.get("warnings") or []),
                    "package_url": data.get("package_url") or "",
                    "zip_url": data.get("zip_url") or "",
                    "batch_url": data.get("batch_url") or "",
                    "result_url": data.get("result_url") or "",
                    "packages": [{"pkg_id": p.get("pkg_id"),
                                  "group_key": p.get("group_key"),
                                  "n_sequences": p.get("n_sequences"),
                                  "package_url": p.get("package_url")}
                                 for p in (data.get("packages") or [])[:50]
                                 if isinstance(p, dict)],
                    "deliverables": [{"name": d.get("name"), "url": d.get("url")}
                                     for d in (data.get("deliverables") or [])[:10]
                                     if isinstance(d, dict)],
                    **common}
        if "task_id" in data:
            return {"type": "task", "task_id": data.get("task_id"),
                    "status": data.get("status"),
                    "job_id": data.get("job_id") or data.get("provider_job_id"),
                    "progress": data.get("progress"),
                    "message": _short_value(data.get("message"), 160),
                    "result_url": data.get("result_url"),
                    "download_url": data.get("download_url"),
                    "result_page": data.get("result_page"), **common}
        if "search_id" in data:
            hits = []
            for h in (data.get("hits") or [])[:5]:
                if isinstance(h, dict):
                    lineage = h.get("lineage")
                    if isinstance(lineage, dict):
                        lineage = " › ".join(str(v) for v in lineage.values() if v not in (None, ""))
                    row = {}
                    for k in ("query", "subject", "pident", "evalue", "segment_name"):
                        if h.get(k) is not None:
                            row[k] = _short_value(h.get(k), 80)
                    if lineage not in (None, ""):
                        row["lineage"] = _short_value(lineage, 100)
                    hits.append(row)
            return {"type": "similarity", "search_id": data.get("search_id"),
                    "status": data.get("status"), "outcome": data.get("outcome"),
                    "count": data.get("count"), "hits": hits, **common}
        return {"type": "object",
                "keys": sorted(str(k) for k in data.keys())[:12],
                "preview": _short_value(json.dumps(data, ensure_ascii=False, default=str), 300),
                **common}
    if isinstance(data, list):
        return {"type": "list", "count": len(data),
                "preview": [_short_value(x, 120) for x in data[:3]], **common}
    if isinstance(data, str):
        return {"type": "text", "chars": len(data), "preview": data[:200], **common}
    return {"type": "raw", "preview": str(text or "")[:240], **common}


def _tool_evidence(text: str) -> Dict[str, Any]:
    """Extract reliability metadata from a tool result without copying data."""
    try:
        payload = json.loads(text)
    except (TypeError, ValueError):
        return {"payload_valid": False}
    if not isinstance(payload, dict):
        return {"payload_valid": False}
    ev: Dict[str, Any] = {"payload_valid": True}
    prov = payload.get("provenance")
    if isinstance(prov, dict):
        if prov.get("source"):
            ev["source"] = str(prov.get("source"))[:80]
        snap = prov.get("snapshot")
        if isinstance(snap, dict) and snap.get("checked_on"):
            ev["snapshot"] = str(snap.get("checked_on"))[:32]
    limits = payload.get("limits")
    if isinstance(limits, dict):
        ev["truncated"] = bool(limits.get("truncated"))
        if limits.get("returned_rows") is not None:
            ev["returned_rows"] = limits.get("returned_rows")
    data = payload.get("data")
    if isinstance(data, dict):
        meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
        dataset = data.get("dataset") if isinstance(data.get("dataset"), str) else meta.get("dataset")
        if isinstance(dataset, str) and dataset.strip():
            ev["dataset"] = dataset.strip()[:120]
        for candidate in (meta.get("total"), data.get("total"), meta.get("record_count")):
            if isinstance(candidate, int) and not isinstance(candidate, bool):
                ev["total"] = candidate
                break
        group_by = meta.get("group_by") if meta.get("group_by") is not None else data.get("group_by")
        if isinstance(group_by, str) and group_by.strip():
            ev["group_by"] = group_by.strip()[:120]
        elif isinstance(group_by, list) and group_by:
            ev["group_by"] = [str(x)[:64] for x in group_by[:3]]
    err = payload.get("error")
    if isinstance(err, dict):
        code = str(err.get("code") or "error")[:64]
        ev["error_code"] = code
        if code == "result_limit":
            ev.setdefault("truncated", True)
    return ev



def _bounded_tool_text(name: str, text: str, max_chars: int) -> str:
    """Return valid JSON within max_chars, preserving envelope clues."""
    minimal = compact_json({"error": {"code": "result_limit"}})
    if max_chars <= len(minimal) + 32:
        return minimal
    if len(text) <= max_chars:
        return text
    note = "Tool result truncated: per-turn tool-result character limit reached."
    parsed = None
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            parsed = obj
    except (TypeError, ValueError):
        parsed = None
    payload: Dict[str, Any] = {
        "tool": name,
        "data": {"truncated": True, "preview": ""},
        "limits": {"returned_rows": None, "truncated": True},
        "notes": [note],
    }
    if isinstance(parsed, dict):
        if isinstance(parsed.get("provenance"), dict):
            payload["provenance"] = parsed["provenance"]
        if isinstance(parsed.get("error"), dict):
            payload["error"] = parsed["error"]
            payload["limits"] = {"returned_rows": None, "truncated": True}
    overhead = len(compact_json(payload))
    room = max_chars - overhead
    if room < 32:
        fallback = compact_json({"error": {"code": "result_limit",
                                           "message": "Tool result truncated: turn limit reached."}})
        return fallback if len(fallback) <= max_chars else minimal
    preview = text[:room]
    payload["data"]["preview"] = preview
    out = compact_json(payload)
    while len(out) > max_chars and preview:
        excess = len(out) - max_chars
        preview = preview[:max(0, len(preview) - max(1, excess))]
        payload["data"]["preview"] = preview
        out = compact_json(payload)
    return out

def _messages_char_count(messages: List[Dict[str, Any]]) -> int:
    total = 0
    for message in messages:
        if not isinstance(message, dict):
            continue
        content = message.get("content")
        if isinstance(content, str):
            total += len(content)
        elif content is not None:
            total += len(compact_json(content))
        calls = message.get("tool_calls")
        if calls:
            total += len(compact_json(calls))
    return total
