#!/usr/bin/env python3
"""Local structured species profile for the controlled agent.

Reads the platform's own reference / virus-vector-host / structure tables and
returns taxonomy, hosts, vectors and structure counts for a species name.  No
network calls, no LLM.  The tables are small (≈16k rows total), so they are
loaded once per process.

Environment:
    PVDB_ROOT   repository root (default: two levels above this file, with a
                fallback to /opt/plant_virus_db/plant_virus_db_pipeline)
"""

from __future__ import annotations

import csv
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple


def _repo_root() -> Path:
    env = os.environ.get("PVDB_ROOT")
    if env:
        return Path(env)
    here = Path(__file__).resolve().parent.parent
    if (here / "docs" / "data" / "Plant_Virus_Ref.Info.tsv").is_file():
        return here
    return Path("/opt/plant_virus_db/plant_virus_db_pipeline")


ROOT = _repo_root()
REF_TSV = ROOT / "docs" / "data" / "Plant_Virus_Ref.Info.tsv"
VECTOR_TSV = ROOT / "8.plant-insect" / "virus_vector_host.tsv"
STRUCT_TSV = ROOT / "15.uniprot_plant_virus_structures" / "structures_index.tsv"


def _norm(value: Any) -> str:
    s = str(value or "").strip().lower()
    # Treat hyphens as spaces so "Bean-pod mottle virus" matches
    # "Bean pod mottle virus" in the reference/vector/structure tables.
    s = s.replace("‐", "-").replace("‑", "-").replace("-", " ")
    s = re.sub(r"\s+", " ", s)
    return s


def _split_names(value: Any) -> Iterable[str]:
    s = str(value or "")
    for part in re.split(r"[;|]", s):
        part = part.strip()
        if part:
            yield part


def _strip_variant(value: str) -> str:
    """Drop a trailing strain/isolate qualifier: 'X virus (BSMV)' -> 'x virus'."""
    s = _norm(value)
    s = re.sub(r"\s*\([^)]*\)\s*$", "", s)
    s = re.sub(r"\s+strain\s+.*$", "", s)
    s = re.sub(r"\s+isolate\s+.*$", "", s)
    return s.strip()


def _split_ids(value: Any) -> List[str]:
    s = str(value or "").strip()
    if not s:
        return []
    return [p.strip() for p in re.split(r"[,;|\s]+", s) if p.strip()]


def _read_tsv(path: Path) -> List[Dict[str, str]]:
    if not path.is_file():
        return []
    try:
        with open(path, encoding="utf-8", errors="replace", newline="") as fh:
            return list(csv.DictReader(fh, delimiter="\t"))
    except Exception:
        return []


def _pick(row: Dict[str, str], *keys: str) -> str:
    for key in keys:
        value = row.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


class _Tables:
    def __init__(self) -> None:
        self.refs: Dict[str, Dict[str, str]] = {}
        self.vectors: Dict[str, List[Dict[str, str]]] = {}
        self.structures: Dict[str, List[Dict[str, str]]] = {}
        self.ref_rows = 0
        self.vector_rows = 0
        self.structure_rows = 0
        self._load_refs()
        self._load_vectors()
        self._load_structures()

    def _load_refs(self) -> None:
        rows = _read_tsv(REF_TSV)
        self.ref_rows = len(rows)
        for row in rows:
            names = []
            for key in ("Species_ICTV", "Species_NCBI", "VMR_Species"):
                names.extend(_split_names(row.get(key)))
            names.extend(_split_names(row.get("Virus name(s)")))
            for name in names:
                key = _norm(name)
                if key and key not in self.refs:
                    self.refs[key] = row

    def _load_vectors(self) -> None:
        rows = _read_tsv(VECTOR_TSV)
        self.vector_rows = len(rows)
        for row in rows:
            name = _pick(row, "Virus Name", "Virus_Name")
            key = _norm(name)
            if key:
                self.vectors.setdefault(key, []).append(row)

    def _load_structures(self) -> None:
        rows = _read_tsv(STRUCT_TSV)
        self.structure_rows = len(rows)
        for row in rows:
            name = _pick(row, "organism", "Organism")
            key = _norm(name)
            if key:
                self.structures.setdefault(key, []).append(row)

    def find_key(self, query: str) -> Optional[str]:
        """Exact match first, then a conservative substring match."""
        q = _norm(query)
        if not q:
            return None
        if q in self.refs or q in self.vectors or q in self.structures:
            return q
        candidates = set()
        for table in (self.refs, self.vectors, self.structures):
            for key in table:
                if q in key or key in q:
                    candidates.add(key)
        if not candidates:
            return None
        # Prefer the shortest candidate: "Cucumber mosaic virus" over a strain.
        return sorted(candidates, key=lambda k: (len(k), k))[0]

    def ref_for(self, names: Iterable[str]) -> Dict[str, str]:
        for name in names:
            for candidate in (_norm(name), _strip_variant(name)):
                if candidate and candidate in self.refs:
                    return self.refs[candidate]
        return {}

    def rows_for(self, table: Dict[str, List[Dict[str, str]]], names: Iterable[str]) -> List[Dict[str, str]]:
        """Collect rows for exact names and for strain-suffixed variants."""
        rows: List[Dict[str, str]] = []
        seen = set()
        for name in names:
            key = _norm(name)
            if not key:
                continue
            keys = [key] if key in table else []
            if not keys:
                keys = sorted(
                    (
                        k
                        for k in table
                        if k.startswith(key + " (")
                        or k.startswith(key + " -")
                        or k.startswith(key + " strain")
                        or k.startswith(key + " isolate")
                    ),
                    key=len,
                )
            for k in keys:
                for row in table.get(k, []):
                    ident = id(row)
                    if ident not in seen:
                        seen.add(ident)
                        rows.append(row)
        return rows


@lru_cache(maxsize=1)
def _tables() -> _Tables:
    return _Tables()


def _merge_unique(values: Iterable[str]) -> List[str]:
    out: List[str] = []
    seen = set()
    for value in values:
        value = str(value or "").strip()
        key = value.lower()
        if value and key not in seen:
            seen.add(key)
            out.append(value)
    return out


def _structure_counts(rows: List[Dict[str, str]]) -> Dict[str, int]:
    pdb = afdb = rvpsd = 0
    for row in rows:
        pdb += len(_split_ids(row.get("pdb_ids")))
        if str(row.get("afdb_model") or "").strip():
            afdb += 1
        if str(row.get("rvpsd_model") or "").strip():
            rvpsd += 1
    return {"pdb": pdb, "afdb": afdb, "rvpsd": rvpsd, "total": pdb + afdb + rvpsd, "rows": len(rows)}


@lru_cache(maxsize=2048)
def get_profile(query: str) -> Dict[str, Any]:
    """Return a structured profile for one species name.

    Shape:
      {available, matched, query, matched_name,
       taxonomy: {family, genus, species_ictv, species_ncbi},
       hosts: [], vectors: [], transmission_modes: [],
       structures: {pdb, afdb, rvpsd, total, rows},
       sources: {ref, vector, structures}}
    """
    t = _tables()
    key = t.find_key(query)
    if key is None:
        return {
            "available": bool(t.ref_rows or t.vector_rows or t.structure_rows),
            "matched": False,
            "query": query,
            "matched_name": "",
            "taxonomy": {},
            "hosts": [],
            "vectors": [],
            "transmission_modes": [],
            "structures": {"pdb": 0, "afdb": 0, "rvpsd": 0, "total": 0, "rows": 0},
            "sources": {
                "ref": str(REF_TSV),
                "vector": str(VECTOR_TSV),
                "structures": str(STRUCT_TSV),
            },
        }

    ref = t.ref_for([key, query])
    matched_name = (
        _pick(ref, "Species_ICTV", "Species_NCBI", "VMR_Species")
        or query
    )
    names = [key, query, matched_name]
    names.extend([_pick(ref, "Species_ICTV"), _pick(ref, "Species_NCBI"), _pick(ref, "VMR_Species")])
    vrows = t.rows_for(t.vectors, names)
    srows = t.rows_for(t.structures, names)
    if not matched_name:
        matched_name = (
            (vrows[0].get("Virus Name") if vrows else "")
            or (srows[0].get("organism") if srows else "")
            or query
        )
    taxonomy = {
        "family": _pick(ref, "VMR_Family", "Family")
        or (vrows[0].get("Virus Family") if vrows else ""),
        "genus": _pick(ref, "VMR_Genus", "Genus")
        or (vrows[0].get("Virus Genus") if vrows else ""),
        "species_ictv": _pick(ref, "Species_ICTV", "VMR_Species"),
        "species_ncbi": _pick(ref, "Species_NCBI"),
    }
    hosts = _merge_unique(
        [_pick(r, "Virus Host", "Host") for r in vrows] + list(_split_names(_pick(ref, "Host")))
    )
    vectors = _merge_unique([_pick(r, "Vector") for r in vrows])
    modes = _merge_unique([_pick(r, "Virus Transmission Mode") for r in vrows])

    return {
        "available": True,
        "matched": True,
        "query": query,
        "matched_name": matched_name,
        "taxonomy": taxonomy,
        "hosts": hosts[:50],
        "vectors": vectors[:50],
        "transmission_modes": modes[:20],
        "structures": _structure_counts(srows),
        "sources": {
            "ref": str(REF_TSV),
            "vector": str(VECTOR_TSV),
            "structures": str(STRUCT_TSV),
        },
    }


def summary_lines(profile: Dict[str, Any]) -> List[str]:
    """Human-readable bullet lines for the agent answer."""
    if not profile or not profile.get("matched"):
        return []
    tax = profile.get("taxonomy") or {}
    lines = []
    bits = []
    if tax.get("family"):
        bits.append("family " + tax["family"])
    if tax.get("genus"):
        bits.append("genus " + tax["genus"])
    if bits:
        lines.append("Taxonomy: " + "; ".join(bits) + ".")
    if profile.get("hosts"):
        lines.append("Recorded hosts: " + "; ".join(profile["hosts"][:8]) + ".")
    if profile.get("vectors"):
        lines.append("Recorded vectors: " + "; ".join(profile["vectors"][:8]) + ".")
    st = profile.get("structures") or {}
    if st.get("total"):
        lines.append(
            "Structures: PDB %d, AlphaFoldDB %d, RVPSD %d (total %d)."
            % (st.get("pdb", 0), st.get("afdb", 0), st.get("rvpsd", 0), st.get("total", 0))
        )
    return lines


def find_viruses(
    family: str = "",
    vector: str = "",
    require_structure: bool = True,
    limit: int = 5,
) -> List[Dict[str, Any]]:
    """Find viruses matching a family and/or vector, optionally with structures.

    Used by the multi-hop benchmark ("name a virus in family F transmitted by V
    with a structure record").  Deterministic; no network.
    """
    t = _tables()
    fam = _norm(family)
    vec = _norm(vector)
    seen = set()
    out: List[Dict[str, Any]] = []
    for vrows in t.vectors.values():
        for row in vrows:
            name = _pick(row, "Virus Name")
            if not name or name in seen:
                continue
            row_family = _pick(row, "Virus Family")
            if fam and fam not in _norm(row_family):
                continue
            row_vector = _pick(row, "Vector")
            if vec and vec not in _norm(row_vector):
                continue
            profile = get_profile(name)
            if fam and fam not in _norm((profile.get("taxonomy") or {}).get("family")):
                continue
            structures = profile.get("structures") or {}
            if require_structure and int(structures.get("total") or 0) <= 0:
                continue
            seen.add(name)
            out.append(
                {
                    "virus": name,
                    "family": (profile.get("taxonomy") or {}).get("family") or row_family,
                    "genus": (profile.get("taxonomy") or {}).get("genus", ""),
                    "vector": row_vector,
                    "hosts": profile.get("hosts", [])[:5],
                    "structures": structures,
                }
            )
            if len(out) >= max(1, min(int(limit), 20)):
                return out
    return out


__all__ = ["get_profile", "summary_lines", "find_viruses", "ROOT"]
