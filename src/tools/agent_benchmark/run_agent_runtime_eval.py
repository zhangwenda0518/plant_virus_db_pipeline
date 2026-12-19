#!/usr/bin/env python3
"""Tool-surface evaluation for the PVDB agent runtime (no LLM required).

For each benchmark question it takes the subject entity from the record's
``formalization`` (falling back to ``required_entities[0]``), calls a fixed
read-only tool sequence through the shared ToolRegistry:

  global_search(subject) -> resolve_virus_name(subject) -> virus_profile(subject)

and measures how many of the record's ``required_entities`` appear in the
returned JSON envelopes (case-insensitive substring), plus latency and tool
errors.  This checks that the hosted/in-product tools actually surface the
facts the dataset expects; it is **not** an LLM QA score and must not be
reported as benchmark accuracy.

Usage::

    python src/tools/agent_benchmark/run_agent_runtime_eval.py --limit 20
    python src/tools/agent_benchmark/run_agent_runtime_eval.py --types taxonomy,host_vector
    python src/tools/agent_benchmark/run_agent_runtime_eval.py --api-url http://127.0.0.1:5010/api/v1

Outputs (default): ``out/agent_runtime_eval.json`` + ``out/agent_runtime_eval.md``.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
API_DIR = ROOT / "src/web/api_gateway"
for p in (str(API_DIR), str(HERE)):
    if p not in sys.path:
        sys.path.insert(0, p)

from agent_runtime.registry import CallContext  # noqa: E402
from agent_runtime.tasks import TaskStore  # noqa: E402
from agent_runtime.pvdb_tools import ApiClient, build_registry  # noqa: E402
from run_eval import load_dataset, norm_text, percentile  # noqa: E402

DEFAULT_DATASET = HERE / "dataset.jsonl"
DEFAULT_API = "https://39.106.101.94/api/v1"
DEFAULT_OUT = ROOT / "out" / "agent_runtime_eval.json"
DEFAULT_REPORT = ROOT / "out" / "agent_runtime_eval.md"
TOOL_SEQUENCE = ("global_search", "resolve_virus_name", "virus_profile")


def _subject(record: Dict[str, Any]) -> str:
    formal = record.get("formalization") or {}
    for key in ("subject", "virus", "name"):
        if isinstance(formal.get(key), str) and formal[key].strip():
            return formal[key].strip()
    ents = record.get("required_entities") or []
    return str(ents[0]).strip() if ents else str(record.get("question") or "")[:120]


def _match_entities(required: List[str], blob: str) -> Dict[str, Any]:
    norm = norm_text(blob)
    found, missing = [], []
    for entity in required:
        needle = norm_text(entity)
        if needle and needle in norm:
            found.append(entity)
        else:
            missing.append(entity)
    return {
        "required": len(required),
        "found": len(found),
        "found_entities": found,
        "missing_entities": missing,
        "all_found": len(missing) == 0,
    }


def run_case(record: Dict[str, Any], registry, *, timeout_sleep: float = 0.0) -> Dict[str, Any]:
    subject = _subject(record)
    started = time.perf_counter()
    outputs: Dict[str, str] = {}
    errors: List[str] = []
    ctx = CallContext(token_id="benchmark")
    calls = []
    for tool, args in (
        ("global_search", {"q": subject, "limit": 10}),
        ("resolve_virus_name", {"query": subject}),
        ("virus_profile", {"name": subject}),
    ):
        t0 = time.perf_counter()
        text, is_error = registry.call(tool, args, ctx)
        calls.append({
            "tool": tool,
            "is_error": bool(is_error),
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "chars": len(text),
        })
        outputs[tool] = text
        if is_error:
            errors.append("%s: %s" % (tool, text[:200]))
    latency_ms = round((time.perf_counter() - started) * 1000.0, 1)
    blob = "\n".join(outputs.values())
    match = _match_entities(record.get("required_entities") or [], blob)
    if timeout_sleep > 0:
        time.sleep(timeout_sleep)
    return {
        "id": record["id"],
        "task_type": record["task_type"],
        "difficulty": record.get("difficulty"),
        "subject": subject,
        "latency_ms": latency_ms,
        "calls": calls,
        "errors": errors,
        **match,
    }


def summarize(cases: List[Dict[str, Any]]) -> Dict[str, Any]:
    n = len(cases)
    if not n:
        return {"n": 0}
    found = sum(c["found"] for c in cases)
    required = sum(c["required"] for c in cases)
    lat = [c["latency_ms"] for c in cases]
    return {
        "n": n,
        "entity_coverage": round(found / required, 4) if required else None,
        "all_entities_found_rate": round(sum(1 for c in cases if c["all_found"]) / n, 4),
        "avg_found_entities": round(found / n, 2),
        "tool_errors": sum(len(c["errors"]) for c in cases),
        "p50_latency_ms": percentile(lat, 50),
        "p95_latency_ms": percentile(lat, 95),
    }


def render_report(result: Dict[str, Any]) -> str:
    meta = result["meta"]
    lines = [
        "# PVDB agent runtime — tool-surface evaluation",
        "",
        "> This is a **tool-surface coverage smoke test** (fixed read-only tool sequence, no LLM).",
        "> It is **not** an LLM QA accuracy score; report it separately from `run_eval.py` results.",
        "",
        "- Generated: %s" % meta["generated_at"],
        "- API base: `%s`" % meta["api_url"],
        "- Dataset: `%s`" % meta["dataset"],
        "- Cases: **%d**%s" % (meta["n_cases"], "" if not meta.get("limit") else " (limit=%d)" % meta["limit"]),
        "- Tools per case: `" + "` → `".join(TOOL_SEQUENCE) + "`",
        "",
        "## Overall",
        "",
        "| Cases | Entity coverage | All entities found | Tool errors | p50 ms | p95 ms |",
        "|---:|---:|---:|---:|---:|---:|",
        "| %d | %s | %s | %d | %s | %s |" % (
            meta["n_cases"], _fmt(result["overall"].get("entity_coverage")),
            _fmt(result["overall"].get("all_entities_found_rate")),
            result["overall"].get("tool_errors", 0),
            _fmt(result["overall"].get("p50_latency_ms"), 0),
            _fmt(result["overall"].get("p95_latency_ms"), 0)),
        "",
        "## By task type",
        "",
        "| Task type | N | Entity coverage | All found | Errors | p50 ms |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for ttype, row in result["by_type"].items():
        lines.append("| `%s` | %d | %s | %s | %d | %s |" % (
            ttype, row["n"], _fmt(row.get("entity_coverage")),
            _fmt(row.get("all_entities_found_rate")), row.get("tool_errors", 0),
            _fmt(row.get("p50_latency_ms"), 0)))
    lines += ["", "## Per-case details", "",
              "| ID | Type | Subject | Entities found | Latency ms | Errors |",
              "|---|---|---|---:|---:|---|"]
    for c in result["cases"]:
        lines.append("| `%s` | %s | %s | %d/%d | %s | %s |" % (
            c["id"], c["task_type"], str(c["subject"]).replace("|", "\\|"),
            c["found"], c["required"], c["latency_ms"],
            "; ".join(e[:80] for e in c["errors"]).replace("|", "\\|") or "—"))
    lines.append("")
    return "\n".join(lines)


def _fmt(value, digits: int = 3) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return ("%." + str(digits) + "f") % value
    return str(value)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
    parser.add_argument("--api-url", default=DEFAULT_API)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--types", default="")
    parser.add_argument("--sleep", type=float, default=0.1)
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--report", default=str(DEFAULT_REPORT))
    args = parser.parse_args(argv)

    records = load_dataset(Path(args.dataset))
    types = {t.strip() for t in args.types.split(",") if t.strip()}
    if types:
        records = [r for r in records if r["task_type"] in types]
    if args.limit > 0:
        records = records[: args.limit]
    if not records:
        raise SystemExit("no cases selected")

    with tempfile.TemporaryDirectory(prefix="pvdb_agent_eval_") as tmp:
        store = TaskStore(str(Path(tmp) / "tasks.db"))
        registry = build_registry(api=ApiClient(args.api_url), task_store=store)
        cases = []
        for i, record in enumerate(records, 1):
            print("[%d/%d] %s %s ..." % (i, len(records), record["id"], record["task_type"]),
                  end="", flush=True)
            case = run_case(record, registry, timeout_sleep=args.sleep)
            cases.append(case)
            print(" %d/%d entities (%d ms)" % (
                case["found"], case["required"], int(case["latency_ms"])))

    by_type: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for c in cases:
        by_type[c["task_type"]].append(c)
    result = {
        "meta": {
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "api_url": args.api_url,
            "dataset": str(Path(args.dataset).resolve()),
            "n_cases": len(cases),
            "limit": args.limit,
            "types": sorted(types),
            "tool_sequence": list(TOOL_SEQUENCE),
            "note": "tool-surface coverage smoke test; not LLM QA accuracy",
        },
        "overall": summarize(cases),
        "by_type": {t: summarize(v) for t, v in sorted(by_type.items())},
        "cases": cases,
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(render_report(result) + "\n", encoding="utf-8")
    print("")
    print("overall:", result["overall"])
    print("Wrote %s" % out_path)
    print("Wrote %s" % report_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
