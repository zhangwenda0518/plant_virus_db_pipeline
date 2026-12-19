#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Canonical module counts and lightweight numeric QC for virus profiles.

The /viruspage/ navigation and the AI-guide module strip must use exactly the
same formula.  Keep this module as the single Python source of truth; the
browser mirror lives in src/web/site/viruspage/app.js::moduleCount().
"""
from __future__ import annotations

import re
from typing import Any


def module_counts(bundle: dict[str, Any] | None) -> dict[str, int]:
    """Return the counts shown on the five profile module tabs.

    Keep in sync with src/web/site/viruspage/app.js::moduleCount().
    """
    b = bundle or {}
    c = b.get("counts") or {}
    g = b.get("genome") or {}
    return {
        "overview": 1,
        "sequence": int(g.get("n_full") or 0),
        "dossier": int(c.get("diseases") or 0)
        + int(c.get("hosts") or 0)
        + int(c.get("vectors") or 0)
        + int(c.get("symptoms") or 0)
        + int(c.get("photos") or 0),
        "regulation": int(c.get("regulations") or 0) + int(c.get("outbreaks") or 0),
        "control": int(c.get("control_strategies") or 0)
        + int(c.get("primers") or 0)
        + int(c.get("lamp") or 0),
    }


def db_counts(bundle: dict[str, Any] | None) -> dict[str, int]:
    """Authoritative counts shown next to the AI narrative."""
    b = bundle or {}
    c = b.get("counts") or {}
    g = b.get("genome") or {}
    values = {
        "sequences": g.get("n_full") or c.get("sequences"),
        "complete_segments": g.get("n_complete") or c.get("complete"),
        "hosts": c.get("hosts"),
        "countries": g.get("n_countries") or c.get("countries"),
        "vectors": c.get("vectors"),
        "papers": c.get("papers") or g.get("papers"),
        "diseases": c.get("diseases"),
        "photos": c.get("photos"),
        "primers": c.get("primers"),
        "lamp": c.get("lamp"),
    }
    return {k: int(v) for k, v in values.items() if v is not None}


def _as_int(raw: str) -> int | None:
    try:
        return int(str(raw).replace(",", ""))
    except (TypeError, ValueError):
        return None


def number_qc(sections: list[dict[str, Any]], bundle: dict[str, Any] | None) -> dict[str, Any]:
    """Flag explicit AI-narrative count claims that disagree with the bundle.

    This deliberately checks only unambiguous phrases ("N accessions",
    "N countries").  It is a guardrail, not a replacement for human review.
    """
    b = bundle or {}
    canonical = db_counts(b)
    text = "\n".join(str(s.get("markdown") or "") for s in (sections or []))
    issues: list[str] = []

    expected_seq = canonical.get("sequences")
    if expected_seq is not None:
        for match in re.finditer(r"(\d[\d,]*)\s+accessions\b", text, re.I):
            prefix = text[max(0, match.start() - 120):match.start()].lower()
            context = text[max(0, match.start() - 120):match.end() + 80].lower()
            if re.search(r"(more than|at least|over|nearly|about|approximately|~|>)\s*$", prefix):
                continue
            if re.search(r"(germplasm|samples|genotypes|cultivars|virome|plant material|种质|份材料|样本)", context):
                continue
            if not re.search(r"(platform sequence database|database contains|genbank|平台序列库|本地序列库)", context):
                continue
            got = _as_int(match.group(1))
            if got is not None and got != expected_seq:
                issues.append(f"accessions {got} != {expected_seq}")

    # Country totals are often quoted for different denominators (all records,
    # complete genomes, Explorer metadata) and some narratives explicitly discuss
    # those differences.  Only flag them when the sentence also makes an
    # explicit "platform sequence database" accession claim; otherwise the
    # canonical db_counts panel is the authoritative display.
    expected_countries = canonical.get("countries")
    if expected_countries is not None:
        for match in re.finditer(r"(\d{1,3})\s+countries\b", text, re.I):
            prefix = text[max(0, match.start() - 120):match.start()].lower()
            context = text[max(0, match.start() - 120):match.end() + 80].lower()
            if re.search(r"(more than|at least|over|nearly|about|approximately|~|>)\s*$", prefix):
                continue
            if re.search(r"(different criteria|side by side|whereas|口径不同|并列)", context):
                continue
            if "platform sequence database" not in context and "平台序列库" not in context:
                continue
            got = _as_int(match.group(1))
            if got is not None and got != expected_countries:
                issues.append(f"countries {got} != {expected_countries}")

    # De-duplicate repeated mentions while preserving order.
    issues = list(dict.fromkeys(issues))
    return {
        "status": "mismatch" if issues else "ok",
        "issues": issues,
    }
