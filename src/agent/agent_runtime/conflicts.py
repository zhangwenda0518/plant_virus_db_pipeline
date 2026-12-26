# -*- coding: utf-8 -*-
"""Deterministic structured conflict detection across PVDP tool evidence.

The detector compares facts returned by different tools/sources in one turn
and reports conflicts without adjudicating them.  Four families are covered:

1. taxonomy conflicts (same entity + field, different values across sources);
2. numeric-count conflicts (e.g. virus_profile hosts vs hosts.range Num_Hosts,
   virus_profile structures vs get_structures);
3. vector evidence-status conflicts (legacy_unverified vs verified_* rows, or
   an answer that treats a legacy_unverified vector record as verified
   without a caveat);
4. citation metadata conflicts (same title with different DOI/PMID, or same
   DOI with different titles).

Records always keep ``status == "unresolved"`` and ``resolution ==
"not_adjudicated"``.  Whether the answer itself discloses the disagreement is
recorded separately in ``answer_disclosed``.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

MAX_CONFLICTS = 8

# ---------------------------------------------------------------------------
# Patterns / field maps
# ---------------------------------------------------------------------------

VECTOR_QUESTION_RE = re.compile(
    r"(?i)\b(?:vectors?|transmi(?:t|ssion|tted|ssible)|vector-borne)\b|"
    r"媒介|介体|传播|传毒"
)
POSITIVE_VECTOR_RE = re.compile(
    r"(?i)\b(?:transmitted\s+by|vector(?:s)?\s+(?:include|includes|is|are|of)|"
    r"vectored\s+by|carried\s+by)\b|传播|媒介|传毒"
)
NEGATED_VECTOR_RE = re.compile(
    r"(?i)\b(?:non-?vector|not\s+(?:a\s+)?vector|not\s+transmitted|"
    r"isn't\s+transmitted|does\s+not\s+transmit)\b|"
    r"不是.{0,8}(?:媒介|介体)|非媒介|不能传播|不传播"
)
CAVEAT_RE = re.compile(
    r"(?i)legacy[_\s-]*unverified|unverified|not\s+validated|"
    r"未经?验证|未验证|证据(?:状态|等级|水平)|evidence\s+status|需要(?:进一步)?验证"
)
DISCLOSE_RE = re.compile(
    r"(?i)\b(?:conflict(?:s|ing)?|contradict(?:s|ed|ion|ory)?|"
    r"disagree(?:s|d|ment)?|inconsistent|unresolved|not\s+adjudicated|"
    r"differ(?:s|ent)?\s+across\s+sources?|different\s+sources?)\b|"
    r"不一致|冲突|矛盾|未裁决|不同来源|存在差异|来源不同|未定论"
)

# Canonical field mapping for taxonomy / identity columns.
TAX_FIELD_MAP = {
    "family": "family",
    "vmr_family": "family",
    "virus family": "family",
    "genus": "genus",
    "vmr_genus": "genus",
    "virus genus": "genus",
    "species": "species",
    "vmr_species": "species",
    "species_ictv": "ictv_species",
    "ictv_name": "ictv_species",
    "ictv_species": "ictv_species",
    "species_ncbi": "species_ncbi",
    "order": "order",
    "realm": "realm",
    "subrealm": "subrealm",
    "kingdom": "kingdom",
    "subkingdom": "subkingdom",
    "phylum": "phylum",
    "subphylum": "subphylum",
    "class": "class",
    "subclass": "subclass",
    "suborder": "suborder",
    "subfamily": "subfamily",
    "subgenus": "subgenus",
    "baltimore": "baltimore",
    "genome": "genome",
    "molecule type": "molecule_type",
    "molecule_type": "molecule_type",
    "taxid": "taxid",
    "ictv_id": "ictv_id",
    "canonical": "canonical",
    "lookup_key": "lookup_key",
    "common_name": "common_name",
    "abbreviation": "abbreviation",
}

# Profile section numeric fields (section key, count key, canonical field).
PROFILE_NUMERIC_SECTIONS = (
    ("hosts", "num_hosts", "num_hosts"),
    ("structures", "records", "structure_records"),
    ("vectors", "triplets", "vector_triplets"),
    ("associations", "pairs", "association_pairs"),
    ("primers", "pairs", "primer_pairs"),
    ("photos", "records", "photo_records"),
    ("symptoms", "records", "symptom_records"),
    ("compounds", "hits", "compound_hits"),
)

ROW_NUMERIC_FIELDS = {
    "num_hosts": "num_hosts",
    "numhosts": "num_hosts",
    "n_hosts": "num_hosts",
    "host_count": "num_hosts",
    "num_host": "num_hosts",
}

ROW_ENTITY_KEYS = (
    "Virus Name", "Virus_Name", "virus_name", "virus", "Virus",
    "name", "Name", "Species_ICTV", "species_ictv", "Species", "species",
    "canonical", "Canonical", "organism", "Organism", "taxon", "Taxon",
)

ROW_VALUES_SKIP = {
    "", "na", "n/a", "none", "null", "unknown", "unassigned", "-", "--",
    "not applicable", "not available",
}

FIELD_SYNONYMS = {
    "family": ("family", "taxonomy", "classification", "科", "分类", "分类学"),
    "genus": ("genus", "taxonomy", "classification", "属", "分类", "分类学"),
    "species": ("species", "taxonomy", "classification", "种", "物种", "分类", "分类学"),
    "ictv_species": ("species", "ictv", "物种", "学名", "分类", "分类学", "taxonomy"),
    "species_ncbi": ("species", "ncbi", "物种", "分类", "taxonomy"),
    "canonical": ("name", "canonical", "名称", "common", "分类", "taxonomy"),
    "lookup_key": ("lookup", "名称", "key"),
    "order": ("order", "taxonomy", "目", "分类"),
    "realm": ("realm", "taxonomy", "域", "分类"),
    "kingdom": ("kingdom", "taxonomy", "界", "分类"),
    "phylum": ("phylum", "taxonomy", "门", "分类"),
    "class": ("class", "taxonomy", "纲", "分类"),
    "subfamily": ("subfamily", "taxonomy", "亚科", "分类"),
    "subgenus": ("subgenus", "taxonomy", "亚属", "分类"),
    "taxid": ("taxid", "taxonomy", "分类号", "分类"),
    "num_hosts": ("host", "hosts", "宿主", "寄主", "count", "数量", "num_hosts"),
    "structure_records": ("structure", "structures", "结构", "pdb", "alphafold"),
    "vector_triplets": ("vector", "vectors", "triplet", "媒介", "传播"),
    "association_pairs": ("association", "pairs", "关联", "宿主"),
    "primer_pairs": ("primer", "primers", "引物"),
    "photo_records": ("photo", "photos", "图片"),
    "symptom_records": ("symptom", "symptoms", "症状"),
    "compound_hits": ("compound", "compounds", "化合物", "药物"),
    "evidence_status": (
        "evidence", "status", "vector", "vectors", "transmission",
        "媒介", "传播", "证据", "验证", "legacy", "unverified",
    ),
    "doi": ("doi", "citation", "reference", "文献", "引用", "title", "标题"),
    "pmid": ("pmid", "citation", "reference", "文献", "引用", "title", "标题"),
    "title": ("title", "citation", "doi", "标题", "文献", "引用", "题名"),
}


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------

def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return "; ".join(str(v) for v in value if v not in (None, ""))
    if isinstance(value, dict):
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def _norm_entity(value: Any) -> str:
    s = _text(value).strip().strip("'\"").casefold()
    return re.sub(r"\s+", " ", s)


def _norm_value(value: Any) -> str:
    s = _text(value).strip().strip("'\"").strip("。.;；,，")
    return re.sub(r"\s+", " ", s).casefold()


def _is_missing_value(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, (list, dict, tuple)):
        return not bool(value)
    if isinstance(value, bool):
        return True
    return _norm_value(value) in ROW_VALUES_SKIP


def _to_int(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value.is_integer():
            return int(value)
        return None
    raw = str(value).strip().replace(",", "")
    if not raw:
        return None
    try:
        if re.fullmatch(r"[+-]?\d+", raw):
            return int(raw)
        f = float(raw)
        if f.is_integer():
            return int(f)
    except (TypeError, ValueError):
        return None
    return None


def _norm_doi(value: Any) -> str:
    raw = _text(value)
    raw = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", raw, flags=re.I)
    raw = re.sub(r"^doi:\s*", "", raw, flags=re.I)
    return raw.rstrip(".,;").strip().casefold()


def _norm_pmid(value: Any) -> str:
    raw = _text(value)
    raw = re.sub(r"^https?://pubmed\.ncbi\.nlm\.nih\.gov/", "", raw, flags=re.I)
    m = re.search(r"(\d{1,10})", raw)
    return m.group(1) if m else ""


def _norm_title(value: Any) -> str:
    raw = _text(value).casefold()
    raw = re.sub(r"<[^>]+>", " ", raw)
    raw = re.sub(r"[^\w\u4e00-\u9fff]+", " ", raw)
    return re.sub(r"\s+", " ", raw).strip()


def _pick(row: Dict[str, Any], keys: Iterable[str]) -> Any:
    for key in keys:
        if key in row and row.get(key) not in (None, ""):
            return row.get(key)
    return None


def _item_payload(item: Dict[str, Any]) -> Dict[str, Any]:
    payload = item.get("payload")
    return payload if isinstance(payload, dict) else {}


def _item_tool(item: Dict[str, Any]) -> str:
    tool = item.get("tool")
    if tool:
        return str(tool)
    payload = _item_payload(item)
    return str(payload.get("tool") or "")


def _item_arguments(item: Dict[str, Any]) -> Dict[str, Any]:
    args = item.get("arguments")
    return args if isinstance(args, dict) else {}


def _snapshot_of(item: Dict[str, Any], payload: Optional[Dict[str, Any]] = None) -> str:
    payload = payload if isinstance(payload, dict) else _item_payload(item)
    candidates: List[Any] = []
    prov = payload.get("provenance") if isinstance(payload, dict) else None
    if isinstance(prov, dict):
        snap = prov.get("snapshot")
        if isinstance(snap, dict):
            candidates.extend([snap.get("checked_on"), snap.get("date"),
                               snap.get("version"), snap.get("snapshot")])
        elif snap not in (None, ""):
            candidates.append(snap)
        candidates.extend([prov.get("checked_on"), prov.get("data_version")])
    data = payload.get("data") if isinstance(payload, dict) else None
    if isinstance(data, dict):
        prov2 = data.get("provenance")
        if isinstance(prov2, dict):
            snap2 = prov2.get("snapshot")
            if isinstance(snap2, dict):
                candidates.append(snap2.get("checked_on"))
            elif snap2 not in (None, ""):
                candidates.append(snap2)
        candidates.extend([data.get("snapshot"), data.get("checked_on")])
    candidates.extend([payload.get("snapshot"), payload.get("checked_on"),
                       item.get("snapshot"), item.get("checked_on")])
    for value in candidates:
        if value not in (None, ""):
            text = _text(value)
            if text:
                return text
    return ""


def _source_of(tool: str, payload: Dict[str, Any], dataset: str = "") -> str:
    if dataset:
        return dataset
    prov = payload.get("provenance") if isinstance(payload, dict) else None
    if isinstance(prov, dict):
        src = prov.get("source")
        if src not in (None, ""):
            return _text(src)
    data = payload.get("data") if isinstance(payload, dict) else None
    if isinstance(data, dict):
        src = data.get("source")
        if src not in (None, ""):
            return _text(src)
    return tool or "unknown"


def _profile_data(item: Dict[str, Any]) -> Dict[str, Any]:
    payload = _item_payload(item)
    candidates: List[Any] = [payload]
    if isinstance(payload.get("data"), dict):
        candidates.append(payload.get("data"))
        nested = payload.get("data")
        if isinstance(nested, dict) and isinstance(nested.get("data"), dict):
            candidates.append(nested.get("data"))
    profile_keys = ("canonical", "ictv_species", "sections", "identity", "taxonomy")
    for obj in candidates:
        if isinstance(obj, dict) and any(k in obj for k in profile_keys):
            return obj
    return {}


def _unwrap_data(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = payload.get("data") if isinstance(payload, dict) else None
    if isinstance(data, dict):
        return data
    return payload if isinstance(payload, dict) else {}


def _extract_rows(payload: Any) -> List[Dict[str, Any]]:
    if not isinstance(payload, dict):
        return []

    def walk(obj: Any, depth: int) -> List[Dict[str, Any]]:
        if depth > 5 or not isinstance(obj, dict):
            return []
        for key in ("data", "rows", "items", "results", "records"):
            value = obj.get(key)
            if isinstance(value, list):
                return [row for row in value if isinstance(row, dict)]
        data = obj.get("data")
        if isinstance(data, dict):
            return walk(data, depth + 1)
        return []

    return walk(payload, 0)


def _dataset_of(item: Dict[str, Any], payload: Dict[str, Any]) -> str:
    args = _item_arguments(item)
    if args.get("dataset"):
        return _text(args.get("dataset"))
    seen: List[Any] = [payload]
    if isinstance(payload.get("data"), dict):
        seen.append(payload.get("data"))
    for obj in seen:
        if not isinstance(obj, dict):
            continue
        meta = obj.get("meta")
        if isinstance(meta, dict) and meta.get("dataset"):
            return _text(meta.get("dataset"))
        if obj.get("dataset"):
            return _text(obj.get("dataset"))
    return ""


# ---------------------------------------------------------------------------
# Entity alias index
# ---------------------------------------------------------------------------

class _AliasIndex:
    """Maps known virus aliases to one stable entity key."""

    def __init__(self) -> None:
        self.map: Dict[str, str] = {}
        self.display: Dict[str, str] = {}
        self.aliases: Dict[str, Set[str]] = {}

    def register(self, alias: Any, key: str, display: Optional[str] = None) -> None:
        norm = _norm_entity(alias)
        if not norm or not key:
            return
        if norm not in self.map:
            self.map[norm] = key
        if display and key not in self.display:
            self.display[key] = _text(display)
        self.aliases.setdefault(key, set()).add(norm)

    def create(self, raw: str, key: Optional[str] = None) -> str:
        norm = _norm_entity(raw)
        if not norm:
            return ""
        key = key or norm
        if key not in self.display:
            self.display[key] = _text(raw)
        self.aliases.setdefault(key, set()).add(norm)
        if norm not in self.map:
            self.map[norm] = key
        return key

    def resolve(self, raw: Any) -> Tuple[str, str]:
        norm = _norm_entity(raw)
        if not norm:
            return "", ""
        key = self.map.get(norm)
        if key:
            return key, self.display.get(key, _text(raw))
        key = self.create(_text(raw))
        return key, self.display.get(key, _text(raw))

    def match_question(self, question: str) -> Tuple[str, str]:
        low = str(question or "").casefold()
        if not low:
            return "", ""
        best: Optional[Tuple[int, str, str]] = None
        for alias, key in self.map.items():
            if len(alias) < 3:
                continue
            if alias in low:
                # Prefer the longest alias match.
                candidate = (len(alias), key, self.display.get(key, alias))
                if best is None or candidate[0] > best[0]:
                    best = candidate
        if not best:
            return "", ""
        return best[1], best[2]

    def alias_list(self, key: str, fallback: str = "") -> List[str]:
        out = list(self.aliases.get(key, set()))
        if fallback:
            fb = _norm_entity(fallback)
            if fb and fb not in out:
                out.append(fb)
        return out


def _profile_primary(item: Dict[str, Any]) -> Tuple[Dict[str, Any], str, List[str]]:
    data = _profile_data(item)
    args = _item_arguments(item)
    canonical = _text(data.get("canonical"))
    ictv = _text(data.get("ictv_species"))
    query = _text(data.get("query"))
    acronym = _text(data.get("acronym"))
    args_name = _text(args.get("name"))
    aliases_raw = data.get("aliases")
    aliases: List[str] = []
    if isinstance(aliases_raw, list):
        aliases.extend(_text(v) for v in aliases_raw if _text(v))
    primary = canonical or query or ictv or args_name
    identity = data.get("identity")
    if not isinstance(identity, dict):
        payload = _item_payload(item)
        identity = payload.get("identity") if isinstance(payload.get("identity"), dict) else {}
    for value in (canonical, ictv, query, acronym, args_name,
                  _text(identity.get("species")), _text(identity.get("common_name")),
                  _text(identity.get("abbreviation"))):
        if value:
            aliases.append(value)
    return data, primary, aliases


def _selected_resolve_rows(rows: List[Dict[str, Any]], query: str) -> List[Dict[str, Any]]:
    """Return only rows matching the resolve query (or the first best hit).

    ``resolve_virus_name`` returns a search-result page (up to 20 alias rows
    across several taxa), not a single canonical resolution.  Treating every
    row as the queried entity creates false taxonomy conflicts.
    """
    if not rows:
        return []
    qnorm = _norm_entity(query)
    if qnorm:
        matched = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            candidates = [
                row.get("Lookup_Key"), row.get("lookup_key"),
                row.get("ICTV_Name"), row.get("ictv_name"),
                row.get("Common_Name"), row.get("common_name"),
                row.get("Abbreviation"), row.get("abbreviation"),
            ]
            if any(_norm_entity(c) == qnorm for c in candidates if _text(c)):
                matched.append(row)
        if matched:
            return matched
        return [r for r in rows[:1] if isinstance(r, dict)]
    return [r for r in rows if isinstance(r, dict)]


def _build_alias_index(
    observed: List[Dict[str, Any]],
    question: str,
) -> _AliasIndex:
    index = _AliasIndex()

    # Pass 1: virus_profile payloads define primary entities + aliases.
    for item in observed:
        if not isinstance(item, dict) or item.get("is_error"):
            continue
        tool = _item_tool(item)
        data = _profile_data(item)
        if tool != "virus_profile" and not (data and "sections" in data):
            continue
        if not data:
            continue
        _, primary, aliases = _profile_primary(item)
        if not primary:
            continue
        key = _norm_entity(primary)
        index.display.setdefault(key, primary)
        index.register(primary, key, primary)
        for alias in aliases:
            index.register(alias, key, primary)

    # Pass 2: resolve_virus_name rows link aliases / ICTV names to entities.
    for item in observed:
        if not isinstance(item, dict) or item.get("is_error"):
            continue
        if _item_tool(item) != "resolve_virus_name":
            continue
        payload = _item_payload(item)
        args = _item_arguments(item)
        query = _text(args.get("query"))
        rows = _extract_rows(payload)
        if not query:
            data = _unwrap_data(payload)
            query = _text(data.get("query"))
        rows = _selected_resolve_rows(rows, query)
        for row in rows:
            ictv = _text(row.get("ICTV_Name") or row.get("ictv_name"))
            lookup = _text(row.get("Lookup_Key") or row.get("lookup_key"))
            common = _text(row.get("Common_Name") or row.get("common_name"))
            abbr = _text(row.get("Abbreviation") or row.get("abbreviation"))
            candidates = [query, lookup, ictv, common, abbr]
            key = ""
            for cand in candidates:
                norm = _norm_entity(cand)
                if norm and norm in index.map:
                    key = index.map[norm]
                    break
            if not key:
                raw = ictv or lookup or query
                if not raw:
                    continue
                key = index.create(raw)
            display = ictv or lookup or query
            for cand in candidates:
                if cand:
                    index.register(cand, key, display)
    return index


# ---------------------------------------------------------------------------
# Fact collection
# ---------------------------------------------------------------------------

def _row_entity_raw(
    row: Dict[str, Any],
    args: Dict[str, Any],
    question: str,
    index: _AliasIndex,
) -> str:
    value = _pick(row, ROW_ENTITY_KEYS)
    if value not in (None, ""):
        return _text(value)
    filters = args.get("filters")
    if isinstance(filters, dict):
        for key in ("Virus Name", "virus_name", "virus", "Species_ICTV",
                    "species_ictv", "Species", "species", "name", "Name"):
            raw = filters.get(key)
            if isinstance(raw, list):
                for entry in raw:
                    if entry not in (None, ""):
                        return _text(entry)
            elif raw not in (None, ""):
                return _text(raw)
    for key in ("q", "name", "query"):
        raw = args.get(key)
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    _, display = index.match_question(question)
    return display


def _add_tax_fact(
    facts: Dict[Tuple[str, str], List[Dict[str, Any]]],
    entity_key: str,
    field: str,
    value: Any,
    tool: str,
    source: str,
    snapshot: str,
) -> None:
    if not entity_key or not field or _is_missing_value(value):
        return
    raw_value = _text(value)
    if not raw_value:
        return
    norm = _norm_value(raw_value)
    if not norm:
        return
    group = facts.setdefault((entity_key, field), [])
    for entry in group:
        if (entry["_norm"] == norm and entry["tool"] == tool
                and entry["source"] == source and entry["snapshot"] == snapshot):
            return
    group.append({
        "value": raw_value,
        "_norm": norm,
        "source": source,
        "tool": tool,
        "snapshot": snapshot,
    })


def _collect_taxonomy_facts(
    observed: List[Dict[str, Any]],
    question: str,
    index: _AliasIndex,
) -> Dict[Tuple[str, str], List[Dict[str, Any]]]:
    facts: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}

    for item in observed:
        if not isinstance(item, dict) or item.get("is_error"):
            continue
        tool = _item_tool(item)
        payload = _item_payload(item)
        args = _item_arguments(item)
        snapshot = _snapshot_of(item, payload)

        # ---- virus_profile -------------------------------------------------
        data = _profile_data(item)
        if data and (tool == "virus_profile" or "sections" in data):
            _, primary, _ = _profile_primary(item)
            if not primary:
                continue
            key, _ = index.resolve(primary)
            source = _source_of(tool or "virus_profile", payload)
            if _text(data.get("canonical")):
                _add_tax_fact(facts, key, "canonical", data.get("canonical"),
                              tool or "virus_profile", source, snapshot)
            if _text(data.get("ictv_species")):
                # Some profile records repeat the common/canonical name in the
                # ictv_species field (e.g. CMV: "cucumber mosaic virus").  Do
                # not treat that display form as a competing ICTV binomial.
                if _norm_value(data.get("ictv_species")) != _norm_value(data.get("canonical")):
                    _add_tax_fact(facts, key, "ictv_species", data.get("ictv_species"),
                                  tool or "virus_profile", source, snapshot)
            identity = data.get("identity")
            if not isinstance(identity, dict):
                identity = payload.get("identity") if isinstance(payload.get("identity"), dict) else {}
            if isinstance(identity, dict) and identity:
                ident_species = identity.get("species")
                ident_source = _text(identity.get("source")) or "reference.names"
                if _text(ident_species):
                    _add_tax_fact(facts, key, "ictv_species", ident_species,
                                  tool or "virus_profile", ident_source, snapshot)
                profile_species = identity.get("profile_species")
                if _text(profile_species):
                    # profile_species is often the display/common name; keep it
                    # in the canonical field rather than comparing it against
                    # ICTV binomials as if it were a competing species name.
                    _add_tax_fact(facts, key, "canonical", profile_species,
                                  tool or "virus_profile", "virus_profile", snapshot)

            sections = data.get("sections")
            sections = sections if isinstance(sections, dict) else {}
            tax_blocks: List[Any] = [sections.get("taxonomy"), data.get("taxonomy")]
            for block in tax_blocks:
                if not isinstance(block, dict):
                    continue
                rows_to_scan: List[Dict[str, Any]] = []
                if isinstance(block.get("row"), dict):
                    rows_to_scan.append(block.get("row"))
                if any(str(k).strip().lower() in TAX_FIELD_MAP for k in block.keys()):
                    rows_to_scan.append(block)
                if isinstance(block.get("taxonomy"), dict):
                    rows_to_scan.append(block.get("taxonomy"))
                for mapping in rows_to_scan:
                    for raw_field, raw_value in mapping.items():
                        field = TAX_FIELD_MAP.get(str(raw_field).strip().lower())
                        if not field or isinstance(raw_value, (dict, list)):
                            continue
                        _add_tax_fact(facts, key, field, raw_value,
                                      tool or "virus_profile", source, snapshot)

        # ---- resolve_virus_name -------------------------------------------
        if tool == "resolve_virus_name":
            rows = _extract_rows(payload)
            data_env = _unwrap_data(payload)
            query = _text(args.get("query")) or _text(data_env.get("query"))
            dataset = _dataset_of(item, payload) or "reference.names"
            source = _source_of(tool, payload, dataset)
            rows = _selected_resolve_rows(rows, query)
            for row in rows:
                ictv = row.get("ICTV_Name") or row.get("ictv_name")
                lookup = row.get("Lookup_Key") or row.get("lookup_key")
                if not _text(ictv) and not _text(lookup):
                    continue
                entity_raw = query or _text(lookup) or _text(ictv)
                key, _ = index.resolve(entity_raw)
                if _text(ictv):
                    _add_tax_fact(facts, key, "ictv_species", ictv,
                                  tool, source, snapshot)
                # Lookup_Key is used as an entity alias above.  It is also
                # recorded only when no ICTV name is available, to avoid
                # treating intentional alias rows as lookup_key conflicts.

        # ---- dataset_query rows -------------------------------------------
        if tool == "dataset_query":
            rows = _extract_rows(payload)
            if not rows:
                continue
            dataset = _dataset_of(item, payload)
            source = _source_of(tool, payload, dataset)
            for row in rows:
                entity_raw = _row_entity_raw(row, args, question, index)
                if not entity_raw:
                    continue
                key, _ = index.resolve(entity_raw)
                for raw_field, raw_value in row.items():
                    field = TAX_FIELD_MAP.get(str(raw_field).strip().lower())
                    if not field or isinstance(raw_value, (dict, list)):
                        continue
                    _add_tax_fact(facts, key, field, raw_value,
                                  tool, source, snapshot)

    return facts


def _collect_numeric_facts(
    observed: List[Dict[str, Any]],
    question: str,
    index: _AliasIndex,
) -> Dict[Tuple[str, str], List[Dict[str, Any]]]:
    facts: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}

    def add(entity_key: str, field: str, value: Optional[int],
            tool: str, source: str, snapshot: str) -> None:
        if not entity_key or value is None:
            return
        group = facts.setdefault((entity_key, field), [])
        for entry in group:
            if (entry["value"] == value and entry["tool"] == tool
                    and entry["source"] == source and entry["snapshot"] == snapshot):
                return
        group.append({
            "value": int(value),
            "_norm": str(int(value)),
            "source": source,
            "tool": tool,
            "snapshot": snapshot,
        })

    for item in observed:
        if not isinstance(item, dict) or item.get("is_error"):
            continue
        tool = _item_tool(item)
        payload = _item_payload(item)
        args = _item_arguments(item)
        snapshot = _snapshot_of(item, payload)

        # ---- virus_profile section counts ---------------------------------
        data = _profile_data(item)
        if data and (tool == "virus_profile" or "sections" in data):
            _, primary, _ = _profile_primary(item)
            if primary:
                key, _ = index.resolve(primary)
                source = _source_of(tool or "virus_profile", payload)
                sections = data.get("sections")
                sections = sections if isinstance(sections, dict) else {}
                for section_name, count_key, field in PROFILE_NUMERIC_SECTIONS:
                    section = sections.get(section_name)
                    if isinstance(section, dict) and count_key in section:
                        value = _to_int(section.get(count_key))
                        add(key, field, value, tool or "virus_profile", source, snapshot)

        # ---- get_structures ------------------------------------------------
        if tool == "get_structures":
            data = _unwrap_data(payload)
            structures = data.get("structures") if isinstance(data, dict) else None
            records: Optional[int] = None
            if isinstance(structures, dict) and "records" in structures:
                records = _to_int(structures.get("records"))
            elif isinstance(structures, (int, float, str)):
                records = _to_int(structures)
            if records is not None:
                raw_entity = (
                    _text(data.get("canonical")) or _text(data.get("ictv_species"))
                    or _text(data.get("query")) or _text(args.get("name"))
                    or index.match_question(question)[1]
                )
                if raw_entity:
                    key, _ = index.resolve(raw_entity)
                    source = _source_of(tool, payload)
                    add(key, "structure_records", records, tool, source, snapshot)

        # ---- dataset_query rows with count columns -------------------------
        if tool == "dataset_query":
            rows = _extract_rows(payload)
            if not rows:
                continue
            dataset = _dataset_of(item, payload)
            source = _source_of(tool, payload, dataset)
            for row in rows:
                entity_raw = _row_entity_raw(row, args, question, index)
                if not entity_raw:
                    continue
                key, _ = index.resolve(entity_raw)
                for raw_field, raw_value in row.items():
                    field = ROW_NUMERIC_FIELDS.get(str(raw_field).strip().lower())
                    if not field:
                        continue
                    value = _to_int(raw_value)
                    add(key, field, value, tool, source, snapshot)
    return facts


# ---------------------------------------------------------------------------
# Vector evidence status
# ---------------------------------------------------------------------------

def _collect_vector_groups(
    observed: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    groups: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for item in observed:
        if not isinstance(item, dict) or item.get("is_error"):
            continue
        if _item_tool(item) != "dataset_query":
            continue
        payload = _item_payload(item)
        args = _item_arguments(item)
        dataset = _dataset_of(item, payload)
        rows = _extract_rows(payload)
        if not rows:
            continue
        has_status = any(
            any(str(k).lower() in ("evidence_status", "evidence status")
                for k in row.keys())
            for row in rows
        )
        is_vector_dataset = dataset.startswith("vectors.") or "vector" in dataset.lower()
        if not is_vector_dataset and not has_status:
            continue
        snapshot = _snapshot_of(item, payload)
        source = _source_of("dataset_query", payload, dataset or "vectors")
        for row in rows:
            status = _pick(row, ("evidence_status", "Evidence_Status", "evidence status"))
            if not _text(status):
                continue
            virus = _text(_pick(row, ("Virus Name", "Virus_Name", "virus_name",
                                      "virus", "name", "Name")))
            vector = _text(_pick(row, ("Vector", "vector", "vector_org",
                                       "Vector_Org", "vector_name", "Vector Name")))
            group_key = (_norm_entity(virus), _norm_entity(vector))
            if not group_key[0] and not group_key[1]:
                continue
            group = groups.setdefault(group_key, {
                "virus": virus,
                "vector": vector,
                "entries": [],
            })
            if not group["virus"] and virus:
                group["virus"] = virus
            if not group["vector"] and vector:
                group["vector"] = vector
            norm_status = _text(status).strip().casefold()
            exists = any(
                e["value_norm"] == norm_status and e["source"] == source
                and e["snapshot"] == snapshot
                for e in group["entries"]
            )
            if not exists:
                group["entries"].append({
                    "value": _text(status).strip(),
                    "value_norm": norm_status,
                    "source": source,
                    "tool": "dataset_query",
                    "snapshot": snapshot,
                })
    return list(groups.values())


# ---------------------------------------------------------------------------
# Citations
# ---------------------------------------------------------------------------

def _collect_citation_rows(
    citations: Optional[List[Dict[str, Any]]],
    observed: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []

    def add(row: Any, tool: str, source: str, snapshot: str) -> None:
        if not isinstance(row, dict):
            return
        title = _text(row.get("title") or row.get("Title"))
        doi_raw = _text(row.get("doi") or row.get("DOI"))
        pmid_raw = _text(row.get("pmid") or row.get("PMID") or row.get("pubmed_id"))
        if not title and not doi_raw and not pmid_raw:
            return
        out.append({
            "title": title,
            "title_norm": _norm_title(title),
            "doi_raw": doi_raw,
            "doi_norm": _norm_doi(doi_raw),
            "pmid_raw": pmid_raw,
            "pmid_norm": _norm_pmid(pmid_raw),
            "tool": _text(row.get("tool")) or tool,
            "source": _text(row.get("source")) or source or tool,
            "snapshot": _text(row.get("snapshot")) or snapshot,
        })

    for row in citations or []:
        if isinstance(row, dict):
            add(row, _text(row.get("tool")) or "citations",
                _text(row.get("source")) or "citations",
                _text(row.get("snapshot")))

    for item in observed:
        if not isinstance(item, dict) or item.get("is_error"):
            continue
        payload = _item_payload(item)
        tool = _item_tool(item) or "citations"
        snapshot = _snapshot_of(item, payload)
        source = _source_of(tool, payload)
        rows = payload.get("citations")
        if isinstance(rows, list):
            for row in rows:
                add(row, tool, source, snapshot)
        data = payload.get("data")
        if isinstance(data, dict):
            nested = data.get("citations")
            if isinstance(nested, list):
                for row in nested:
                    add(row, tool, source, snapshot)
    return out


# ---------------------------------------------------------------------------
# Answer disclosure
# ---------------------------------------------------------------------------

DISCLOSE_NEGATION_PREFIX_RE = re.compile(
    r"(?i)(?:\b(?:no|not|without|never)\s+(?:a\s+|any\s+)?(?:real\s+|actual\s+|clear\s+)?|"
    r"\bno\s+conflict\s+(?:on|about|for|in)\s+|"
    r"没有|并无|无|并非|不存在|不构成)"
)
FIELD_NEGATION_PREFIX_RE = re.compile(
    r"(?i)(?:\bnot\s+(?:on|about|for|in)\s+|\bno\s+conflict\s+(?:on|about)\s+|"
    r"没有|无|不涉及|不存在)"
)


def _negated_prefix(low: str, start: int, pattern: "re.Pattern") -> bool:
    prefix = low[max(0, start - 24):start]
    return bool(pattern.search(prefix))


def _positive_disclosure(segment: str) -> bool:
    low = segment.casefold()
    for match in DISCLOSE_RE.finditer(segment):
        if _negated_prefix(low, match.start(), DISCLOSE_NEGATION_PREFIX_RE):
            continue
        return True
    return False


def _positive_field_synonym(low: str, synonym: str) -> bool:
    start = 0
    while True:
        idx = low.find(synonym, start)
        if idx < 0:
            return False
        if not _negated_prefix(low, idx, FIELD_NEGATION_PREFIX_RE):
            return True
        start = idx + max(1, len(synonym))


def _answer_disclosed(
    answer: str,
    entity: str,
    field: str,
    entity_aliases: Iterable[str],
) -> bool:
    text = str(answer or "")
    if not text.strip() or not DISCLOSE_RE.search(text):
        return False
    segments = re.split(r"[.!?。！？\n;；]+", text)
    tokens: List[str] = []
    for alias in entity_aliases:
        norm = _norm_entity(alias)
        if len(norm) >= 2:
            tokens.append(norm)
    for part in re.split(r"\s*(?:/|\||—|–)\s*", str(entity or "")):
        norm = _norm_entity(part)
        if len(norm) >= 2 and norm not in tokens:
            tokens.append(norm)
    synonyms = [_text(s).casefold() for s in FIELD_SYNONYMS.get(field, (field,))]
    for segment in segments:
        if not _positive_disclosure(segment):
            continue
        low = segment.casefold()
        field_seen = False
        for syn in synonyms:
            if not syn:
                continue
            if syn in low:
                field_seen = True
                if _positive_field_synonym(low, syn):
                    return True
        # Entity-only disclosure (e.g. "Sources disagree on TYLCV") counts
        # only when the sentence does not mention the field at all (negated
        # field mentions such as "not on host counts" remain undisclosed).
        if not field_seen and any(tok and tok in low for tok in tokens):
            return True
    return False


# ---------------------------------------------------------------------------
# Main entry points
# ---------------------------------------------------------------------------

def detect_conflicts(
    question: str,
    answer: str,
    observed: Optional[List[Dict]] = None,
    citations: Optional[List[Dict]] = None,
) -> List[Dict]:
    """Detect structured conflicts across observed tool results/citations."""
    question = str(question or "")
    answer = str(answer or "")
    obs = [item for item in (observed or []) if isinstance(item, dict)]
    index = _build_alias_index(obs, question)

    raw_conflicts: List[Tuple[Dict[str, Any], List[str]]] = []
    seen_keys: Set[Tuple[str, str, Tuple[str, ...]]] = set()

    def add_conflict(
        entity: str,
        field: str,
        values: List[Dict[str, Any]],
        note: str,
        aliases: Optional[Iterable[str]] = None,
    ) -> None:
        entity_text = _text(entity) or "unknown"
        field_text = _text(field) or "unknown"
        # Deduplicate values by normalized value, keep first source.
        unique_values: List[Dict[str, Any]] = []
        seen_values: Set[str] = set()
        for entry in values:
            if not isinstance(entry, dict):
                continue
            norm = _norm_value(entry.get("value"))
            if norm in seen_values:
                continue
            seen_values.add(norm)
            unique_values.append({
                "value": entry.get("value"),
                "source": _text(entry.get("source")),
                "tool": _text(entry.get("tool")),
                "snapshot": _text(entry.get("snapshot")),
            })
        if len(unique_values) < 2:
            return
        dedupe_key = (
            _norm_entity(entity_text),
            field_text,
            tuple(sorted(_norm_value(v["value"]) for v in unique_values)),
        )
        if dedupe_key in seen_keys:
            return
        seen_keys.add(dedupe_key)
        conflict = {
            "entity": entity_text,
            "field": field_text,
            "values": unique_values[:8],
            "status": "unresolved",
            "resolution": "not_adjudicated",
            "note": _text(note),
        }
        alias_list = [a for a in (aliases or []) if a]
        raw_conflicts.append((conflict, alias_list))

    # 1) Taxonomy conflicts --------------------------------------------------
    tax_facts = _collect_taxonomy_facts(obs, question, index)
    for (entity_key, field), entries in tax_facts.items():
        distinct = {}
        origins = set()
        for entry in entries:
            distinct.setdefault(entry["_norm"], entry)
            origins.add((entry["tool"], entry["source"]))
        if len(distinct) < 2 or len(origins) < 2:
            continue
        entity_display = index.display.get(entity_key, entity_key)
        value_entries = []
        for entry in distinct.values():
            value_entries.append({
                "value": entry["value"],
                "source": entry["source"],
                "tool": entry["tool"],
                "snapshot": entry["snapshot"],
            })
        add_conflict(
            entity_display,
            field,
            value_entries,
            "Taxonomy field '%s' has %d distinct values across sources; not adjudicated."
            % (field, len(distinct)),
            index.alias_list(entity_key, entity_display),
        )

    # 2) Numeric count conflicts --------------------------------------------
    numeric_facts = _collect_numeric_facts(obs, question, index)
    for (entity_key, field), entries in numeric_facts.items():
        distinct = {}
        origins = set()
        for entry in entries:
            distinct.setdefault(entry["_norm"], entry)
            origins.add((entry["tool"], entry["source"]))
        if len(distinct) < 2 or len(origins) < 2:
            continue
        entity_display = index.display.get(entity_key, entity_key)
        value_entries = []
        for entry in distinct.values():
            value_entries.append({
                "value": entry["value"],
                "source": entry["source"],
                "tool": entry["tool"],
                "snapshot": entry["snapshot"],
            })
        shown = ", ".join(sorted(distinct.keys(), key=lambda x: (len(x), x)))
        add_conflict(
            entity_display,
            field,
            value_entries,
            "Numeric field '%s' differs across sources (%s); not adjudicated."
            % (field, shown),
            index.alias_list(entity_key, entity_display),
        )

    # 3) Vector evidence-status conflicts -----------------------------------
    question_asks_vector = bool(VECTOR_QUESTION_RE.search(question))
    for group in _collect_vector_groups(obs):
        virus = group["virus"]
        vector = group["vector"]
        entity = ("%s / %s" % (virus, vector)).strip(" /") or vector or virus
        if not entity:
            continue
        aliases = [virus, vector] if vector else [virus]
        statuses = {e["value_norm"] for e in group["entries"]}
        has_legacy = "legacy_unverified" in statuses
        has_verified = any(s.startswith("verified_") for s in statuses)
        if has_legacy and has_verified:
            values = [{
                "value": e["value"],
                "source": e["source"],
                "tool": e["tool"],
                "snapshot": e["snapshot"],
            } for e in group["entries"]]
            add_conflict(
                entity,
                "evidence_status",
                values,
                "Vector evidence_status contains legacy_unverified and verified_* "
                "records for the same virus/vector; not adjudicated.",
                aliases,
            )
            continue
        if not has_legacy or not question_asks_vector:
            continue
        ans_low = answer.casefold()
        vector_mention = bool(vector and len(vector) >= 3 and vector.casefold() in ans_low)
        virus_mention = bool(virus and len(virus) >= 3 and virus.casefold() in ans_low)
        mentioned = vector_mention or (virus_mention and not vector)
        if not mentioned:
            continue
        if CAVEAT_RE.search(answer) or NEGATED_VECTOR_RE.search(answer):
            continue
        # Require the answer to read as an affirmative vector statement (or at
        # least contain the vector name in a vector question).
        values = [{
            "value": e["value"],
            "source": e["source"],
            "tool": e["tool"],
            "snapshot": e["snapshot"],
        } for e in group["entries"] if e["value_norm"] == "legacy_unverified"]
        values.append({
            "value": "treated_as_verified_in_answer",
            "source": "answer",
            "tool": "answer",
            "snapshot": "",
        })
        add_conflict(
            entity,
            "evidence_status",
            values,
            "Question asks about vectors and the answer presents legacy_unverified "
            "evidence as verified without a caveat; not adjudicated.",
            aliases,
        )

    # 4) Citation metadata conflicts ----------------------------------------
    cit_rows = _collect_citation_rows(citations, obs)

    # 4a) Same title -> different DOI
    by_title: Dict[str, List[Dict[str, Any]]] = {}
    for row in cit_rows:
        if row["title_norm"]:
            by_title.setdefault(row["title_norm"], []).append(row)
    for title_norm, rows in by_title.items():
        title_display = rows[0]["title"]
        doi_entries: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            if row["doi_norm"] and row["doi_norm"] not in doi_entries:
                doi_entries[row["doi_norm"]] = {
                    "value": row["doi_raw"],
                    "source": row["source"],
                    "tool": row["tool"],
                    "snapshot": row["snapshot"],
                }
        if len(doi_entries) >= 2:
            add_conflict(
                title_display,
                "doi",
                list(doi_entries.values()),
                "Same citation title maps to %d different DOIs; not adjudicated."
                % len(doi_entries),
                [title_display],
            )
        pmid_entries: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            if row["pmid_norm"] and row["pmid_norm"] not in pmid_entries:
                pmid_entries[row["pmid_norm"]] = {
                    "value": row["pmid_norm"],
                    "source": row["source"],
                    "tool": row["tool"],
                    "snapshot": row["snapshot"],
                }
        if len(pmid_entries) >= 2:
            add_conflict(
                title_display,
                "pmid",
                list(pmid_entries.values()),
                "Same citation title maps to %d different PMIDs; not adjudicated."
                % len(pmid_entries),
                [title_display],
            )

    # 4b) Same DOI -> different title
    by_doi: Dict[str, List[Dict[str, Any]]] = {}
    for row in cit_rows:
        if row["doi_norm"]:
            by_doi.setdefault(row["doi_norm"], []).append(row)
    for doi_norm, rows in by_doi.items():
        title_entries: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            if row["title_norm"] and row["title_norm"] not in title_entries:
                title_entries[row["title_norm"]] = {
                    "value": row["title"],
                    "source": row["source"],
                    "tool": row["tool"],
                    "snapshot": row["snapshot"],
                }
        if len(title_entries) >= 2:
            doi_display = rows[0]["doi_raw"] or doi_norm
            add_conflict(
                doi_display,
                "title",
                list(title_entries.values()),
                "Same DOI maps to %d different citation titles; not adjudicated."
                % len(title_entries),
                [doi_display],
            )

    # Cap + finalize ids / answer_disclosed.
    out: List[Dict[str, Any]] = []
    for idx, (conflict, aliases) in enumerate(raw_conflicts[:MAX_CONFLICTS], 1):
        disclosed = _answer_disclosed(
            answer, conflict["entity"], conflict["field"], aliases)
        out.append({
            "id": "conflict_%d" % idx,
            "entity": conflict["entity"],
            "field": conflict["field"],
            "values": conflict["values"],
            "status": "unresolved",
            "resolution": "not_adjudicated",
            "note": conflict["note"],
            "answer_disclosed": bool(disclosed),
        })
    return out


def summarize_conflicts(conflicts: Optional[List[Dict[str, Any]]]) -> Dict[str, int]:
    rows = [c for c in (conflicts or []) if isinstance(c, dict)]
    total = len(rows)
    unresolved = sum(
        1 for c in rows if str(c.get("status") or "unresolved") == "unresolved")
    disclosed = sum(1 for c in rows if c.get("answer_disclosed"))
    high_risk = sum(
        1 for c in rows
        if str(c.get("status") or "unresolved") == "unresolved"
        and not c.get("answer_disclosed")
    )
    return {
        "total": total,
        "unresolved": unresolved,
        "disclosed": disclosed,
        "high_risk": high_risk,
    }


__all__ = ["detect_conflicts", "summarize_conflicts"]
