#!/usr/bin/env python3
"""OneKP virus–host association lookup (the 118-record manuscript layer).

Reads ``src/tools/onekp_virus/virus_host_full_analysis.csv`` once and answers whether
a virus–host pair is a known / extended / novel association.  No network, no
LLM.

Environment:
    PVDB_ROOT   repository root (same convention as species_profile.py)
"""

from __future__ import annotations

import csv
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _repo_root() -> Path:
    env = os.environ.get("PVDB_ROOT")
    if env:
        return Path(env)
    here = Path(__file__).resolve().parent.parent.parent.parent
    if (here / "src/tools/onekp_virus" / "virus_host_full_analysis.csv").is_file():
        return here
    return Path("/opt/plant_virus_db/plant_virus_db_pipeline")


CSV_PATH = _repo_root() / "src/tools/onekp_virus" / "virus_host_full_analysis.csv"


def _norm(value: Any) -> str:
    s = str(value or "").strip().lower()
    s = s.replace("‐", "-").replace("‑", "-").replace("-", " ")
    s = re.sub(r"\s+", " ", s)
    return s


def _read_rows() -> List[Dict[str, str]]:
    if not CSV_PATH.is_file():
        return []
    try:
        with open(CSV_PATH, encoding="utf-8-sig", errors="replace", newline="") as fh:
            return list(csv.DictReader(fh))
    except Exception:
        return []


class _Index:
    def __init__(self) -> None:
        self.rows = _read_rows()
        self.pairs: Dict[Tuple[str, str], List[Dict[str, str]]] = {}
        self.by_virus: Dict[str, List[Dict[str, str]]] = {}
        for row in self.rows:
            virus = _norm(row.get("virus"))
            host = _norm(row.get("host_species"))
            if not virus:
                continue
            self.by_virus.setdefault(virus, []).append(row)
            if host:
                self.pairs.setdefault((virus, host), []).append(row)

    def find_virus(self, query: str) -> Optional[str]:
        q = _norm(query)
        if not q:
            return None
        if q in self.by_virus:
            return q
        candidates = [k for k in self.by_virus if q in k or k in q]
        if not candidates:
            return None
        return sorted(candidates, key=lambda k: (len(k), k))[0]


@lru_cache(maxsize=1)
def _index() -> _Index:
    return _Index()


@lru_cache(maxsize=2048)
def lookup(virus: str, host: str = "") -> Dict[str, Any]:
    """Return the OneKP association category for a virus–host pair.

    Shape:
      {available, matched, virus, host, category, categories, n_records,
       db_matched_name, detail, source}
    """
    idx = _index()
    if not idx.rows:
        return {
            "available": False,
            "matched": False,
            "virus": virus,
            "host": host,
            "category": "",
            "categories": [],
            "n_records": 0,
            "db_matched_name": "",
            "detail": "",
            "source": str(CSV_PATH),
        }

    virus_key = idx.find_virus(virus)
    host_key = _norm(host)
    rows: List[Dict[str, str]] = []
    if virus_key:
        if host_key:
            rows = idx.pairs.get((virus_key, host_key), [])
            if not rows:
                # Tolerate a host genus/family in the question.
                for (v, h), pair_rows in idx.pairs.items():
                    if v == virus_key and (host_key in h or h in host_key):
                        rows.extend(pair_rows)
        else:
            rows = idx.by_virus.get(virus_key, [])

    if not rows:
        # If the virus is known but the host is not, expose the recorded hosts.
        suggestions = []
        if virus_key:
            suggestions = sorted({r.get("host_species", "") for r in idx.by_virus.get(virus_key, [])})
        return {
            "available": True,
            "matched": False,
            "virus": virus,
            "host": host,
            "category": "",
            "categories": [],
            "n_records": 0,
            "db_matched_name": "",
            "detail": "",
            "suggested_hosts": suggestions[:12],
            "source": str(CSV_PATH),
        }

    categories = sorted({str(r.get("category") or "").strip() for r in rows if str(r.get("category") or "").strip()})
    first = rows[0]
    return {
        "available": True,
        "matched": True,
        "virus": first.get("virus", virus),
        "host": first.get("host_species", host),
        "category": categories[0] if categories else "",
        "categories": categories,
        "n_records": len(rows),
        "db_matched_name": str(first.get("db_matched_name") or ""),
        "detail": str(first.get("detail") or ""),
        "coverage": first.get("coverage", ""),
        "depth": first.get("depth", ""),
        "reads": first.get("reads", ""),
        "source": str(CSV_PATH),
    }


def summary_line(result: Dict[str, Any]) -> str:
    if not result or not result.get("matched"):
        return ""
    return "OneKP association: %s (%s–%s; %d record(s))." % (
        result.get("category") or "recorded",
        result.get("virus") or "virus",
        result.get("host") or "host",
        int(result.get("n_records") or 0),
    )


__all__ = ["lookup", "summary_line", "CSV_PATH"]
