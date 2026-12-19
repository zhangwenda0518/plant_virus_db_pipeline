# -*- coding: utf-8 -*-
"""Check that README's tool table matches the live registry (CI guard).

Adapted from PhageAgent-MCP's ``scripts/check_tools_doc.py``: the tool table
between ``<!-- tools:begin -->`` and ``<!-- tools:end -->`` plus every
"<N> tools" phrase must match the registry, so docs cannot drift when a tool
is added or renamed.

Usage::

    python -m agent_runtime.check_docs README.md
"""
from __future__ import annotations

import re
import sys
import tempfile
from pathlib import Path
from typing import Iterable, List, Optional

HERE = Path(__file__).resolve().parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))

BEGIN, END = "<!-- tools:begin -->", "<!-- tools:end -->"
_ROW = re.compile(r"^\s*(?:\||[-*])\s*`([a-z][a-z0-9_]*)`", re.M)
_COUNT = re.compile(r"\b(\d+)\s+tools?\b")


def doc_tool_names(text: str) -> Optional[List[str]]:
    """Rows of the first tools block that actually contains table rows.

    The prose may mention the marker names in backticks; require a real
    fenced block (BEGIN ... END with a Markdown table/list inside).
    """
    pos = 0
    found_block = False
    while True:
        start = text.find(BEGIN, pos)
        if start < 0:
            break
        end = text.find(END, start + len(BEGIN))
        if end < 0:
            break
        found_block = True
        rows = _ROW.findall(text[start + len(BEGIN):end])
        if rows:
            return rows
        pos = end + len(END)
    return [] if found_block else None


def compare(served: Iterable[str], docs: dict) -> List[str]:
    served_set = set(served)
    failures: List[str] = []
    for label, text in docs.items():
        names = doc_tool_names(text)
        if names is None:
            failures.append("%s: no %s ... %s block" % (label, BEGIN, END))
            continue
        listed = set(names)
        missing = sorted(served_set - listed)
        extra = sorted(listed - served_set)
        if missing:
            failures.append("%s: served but not documented: %s" % (label, ", ".join(missing)))
        if extra:
            failures.append("%s: documented but not served: %s" % (label, ", ".join(extra)))
        dupes = sorted({n for n in names if names.count(n) > 1})
        if dupes:
            failures.append("%s: listed more than once: %s" % (label, ", ".join(dupes)))
        for count in sorted({int(c) for c in _COUNT.findall(text)} - {len(served_set)}):
            failures.append("%s: says %d tools, registry has %d" % (label, count, len(served_set)))
    return failures


def live_tool_names() -> List[str]:
    from agent_runtime.pvdb_tools import ApiClient, build_registry
    from agent_runtime.tasks import TaskStore
    with tempfile.TemporaryDirectory() as tmp:
        registry = build_registry(api=ApiClient(), task_store=TaskStore(str(Path(tmp) / "tasks.db")))
        return registry.names()


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args:
        paths = [Path(a) for a in args]
    else:
        paths = [HERE / "README.md"]
        page = HERE.parents[1].parent.parent / "src/web/site" / "help" / "mcp.html"
        if page.is_file():
            paths.append(page)
    docs = {str(p): p.read_text(encoding="utf-8") for p in paths}
    failures = compare(live_tool_names(), docs)
    if failures:
        print("FAIL")
        for line in failures:
            print(" -", line)
        return 1
    print("OK: %d tools match %s" % (len(live_tool_names()), ", ".join(map(str, paths))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
