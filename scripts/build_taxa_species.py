#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scripts/build_taxa_species.py

把 /taxa/ 知识库补到**种（species）**一级。

数据来源
--------
- ``data/site/taxa/family/*.json``
    科页里的 ``species`` 表 = 本地 plant virus info 记录层（5,095 个去重物种），
    自带记录/完整基因组/寄主/国家/引物/结构/DPV/症状计数。
- ``src/web/site/phylo/data/plant_taxa.tsv``
    ICTV MSL41 植物病毒物种表（2,637 种）。其中 422 种没有本地记录，
    旧版科属页只显示有记录的物种，这一层把 MSL41-only 物种也补齐。
- ``data/site/dpv_descriptions.json``
    DPVweb 描述全文的本地镜像（363 篇，2026-11-25 构建）。DPV 站点外部不可达
    时，种级页仍可离线阅读全文、图注和参考文献。
- ``data/site/virus_entity_lookup.json`` / ``virus_host_full.json`` /
  ``virus_country_reported.json`` / ``virus_aliases.json`` / ``name_mapping.tsv``
    异名、寄主、国家、证据/法规/疫情计数与站内链接。

产物
----
::

    data/site/taxa/species/<slug>.json    每物种一页（5,500+）
    data/site/taxa/species_index.json     种级搜索索引（名称/异名/DPV 标记）
    data/site/taxa/by_name.json           追加 species 条目（供 ?taxon= 深链）

用法
----
    python scripts/build_taxa_species.py
    python scripts/build_taxa_species.py --dry-run
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
TAXA = ROOT / "data" / "site" / "taxa"
OUT = TAXA / "species"
DPV = ROOT / "data" / "site" / "dpv_descriptions.json"
EPPO = ROOT / "data" / "site" / "eppo_datasheets.json"
EPPO_TREE = ROOT / "data" / "site" / "eppo_taxonomy.json"
DPV_IMG = ROOT / "data" / "site" / "dpv_images"
ENTITY = ROOT / "data" / "site" / "virus_entity_lookup.json"
HOSTS = ROOT / "data" / "site" / "virus_host_full.json"
COUNTRIES = ROOT / "data" / "site" / "virus_country_reported.json"
ALIASES = ROOT / "data" / "site" / "virus_aliases.json"
NAME_MAPPING = ROOT / "data" / "site" / "name_mapping.tsv"
CROSSWALK = ROOT / "data" / "site" / "species_crosswalk.tsv"
REF_INFO = ROOT / "data" / "site" / "Plant_Virus_Ref.Info.tsv"
PLANT_TAXA = ROOT / "src/web/site" / "phylo" / "data" / "plant_taxa.tsv"
INDEX = TAXA / "index.json"
BY_NAME = TAXA / "by_name.json"

MAX_SYNONYMS = 24
MAX_INDEX_ALIASES = 8
MAX_TOP = 12


def norm(value) -> str:
    """与 build_taxa_kb.py 一致的名称归一化。"""
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"\([^)]*\)", " ", text.lower())
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def slugify(value) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower()
    return text or "species"


def as_int(value) -> int:
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return 0


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def load_aliases() -> tuple[dict[str, set], dict[str, set]]:
    """Return (aliases_by_canon_norm, canon_by_alias_norm).

    ``virus_aliases.json`` 的 ``alias`` 值是 canonical 索引（int 或 int 列表），
    不是名称，不能直接当别名用。
    """
    data = read_json(ALIASES) if ALIASES.exists() else {}
    canon = data.get("canon") or []
    by_canon: dict[str, set] = defaultdict(set)
    by_alias: dict[str, set] = defaultdict(set)
    for alias, idxs in (data.get("alias") or {}).items():
        if not isinstance(idxs, list):
            idxs = [idxs]
        for idx in idxs:
            try:
                name = str(canon[int(idx)])
            except (ValueError, IndexError, TypeError):
                continue
            key = norm(name)
            if not key:
                continue
            by_canon[key].add(alias)
            by_alias[norm(alias)].add(name)
    return by_canon, by_alias


def load_name_mapping() -> tuple[
        dict[str, set], dict[str, set], dict[str, str], dict[str, str],
        dict[str, dict[str, int]], dict[str, dict[str, int]]]:
    """ICTV binomial <-> NCBI/common name + abbreviation + 出现次数（name_mapping.tsv）。

    同一 ICTV 名常对应多条 NCBI 记录（株系/分离物）；出现次数最多的通常是最规范的
    物种常用名（如 "potato virus Y" 而不是 "Spiraea potyvirus"）。
    """
    by_ictv: dict[str, set] = defaultdict(set)
    by_common: dict[str, set] = defaultdict(set)
    abbr_ictv: dict[str, str] = {}
    abbr_common: dict[str, str] = {}
    count_ictv: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    count_common: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    if not NAME_MAPPING.exists():
        return by_ictv, by_common, abbr_ictv, abbr_common, count_ictv, count_common
    with NAME_MAPPING.open(encoding="utf-8", errors="replace") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            ictv = (row.get("ICTV_Name") or "").strip()
            common = (row.get("Common_Name") or "").strip()
            abbr = (row.get("Abbreviation") or "").strip()
            if not ictv or not common:
                continue
            ictv_key, common_key = norm(ictv), norm(common)
            by_ictv[ictv_key].add(common)
            by_common[common_key].add(ictv)
            count_ictv[ictv_key][common_key] += 1
            count_common[common_key][ictv_key] += 1
            if abbr:
                abbr_ictv.setdefault(ictv_key, abbr)
                abbr_common.setdefault(common_key, abbr)
    return by_ictv, by_common, abbr_ictv, abbr_common, count_ictv, count_common


def load_pair_maps() -> tuple[dict[str, set], dict[str, set]]:
    """species_crosswalk + Ref.Info 里的 ICTV <-> NCBI 名称对（兜底）。"""
    ictv_to_ncbi: dict[str, set] = defaultdict(set)
    ncbi_to_ictv: dict[str, set] = defaultdict(set)
    if CROSSWALK.exists():
        with CROSSWALK.open(encoding="utf-8", errors="replace") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                ictv = (row.get("ictv_name") or "").strip()
                for common in (row.get("ncbi_names") or "").split(";"):
                    common = common.strip()
                    if ictv and common:
                        ictv_to_ncbi[norm(ictv)].add(common)
                        ncbi_to_ictv[norm(common)].add(ictv)
    if REF_INFO.exists():
        with REF_INFO.open(encoding="utf-8", errors="replace") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                ictv = (row.get("Species_ICTV") or "").strip()
                common = (row.get("Species_NCBI") or "").strip()
                if ictv and common:
                    ictv_to_ncbi[norm(ictv)].add(common)
                    ncbi_to_ictv[norm(common)].add(ictv)
    return ictv_to_ncbi, ncbi_to_ictv


_BINOMIAL_GENUS_RE = re.compile(r"(?:virus|viroid|satellite)$", re.I)


def looks_binomial(name: str) -> bool:
    """ICTV 双名法：属名（以 virus/viroid/satellite 结尾）+ 小写种加词。"""
    parts = str(name or "").split()
    if len(parts) < 2:
        return False
    if not _BINOMIAL_GENUS_RE.search(parts[0]):
        return False
    return parts[1][:1].islower()


def choose_name(candidates, want: str, species_keys: set[str], exclude_key: str,
                counts: dict[str, int] | None = None) -> str:
    """从候选名里挑一个作为 ICTV / NCBI 主名。

    want="ictv" 只接受双名法；want="ncbi" 优先带 virus/viroid/satellite/associated
    的常用名，避免把 "Potato Mottle" 这类病害名当病毒名。``counts`` 是同一来源里
    该候选名的出现次数，用来压过株系/分离物名称。
    """
    best = ""
    best_score = None
    seen = set()
    counts = counts or {}
    for raw in candidates:
        name = str(raw or "").strip()
        key = norm(name)
        if not key or key == exclude_key or key in seen:
            continue
        binomial = looks_binomial(name)
        if want == "ictv" and not binomial:
            continue
        if want == "ncbi" and binomial:
            continue
        seen.add(key)
        virus_like = bool(re.search(r"(virus|viroid|satellite|associated)", name, re.I))
        strain_like = bool(re.search(
            r"\b(strain|isolate|variant|wilga|ntn|nnp|ps)\b|\d", name, re.I))
        score = (
            counts.get(key, 0),
            0 if strain_like else 1,
            1 if virus_like else 0,
            1 if name[:1].isupper() else 0,
            -len(name),
        )
        if best_score is None or score > best_score:
            best_score = score
            best = name
    return best


def display_case(name: str) -> str:
    """NCBI 常用名首字母小写时，展示层统一大写（"garlic virus C" -> "Garlic virus C"）。"""
    name = str(name or "").strip()
    if name[:1].islower():
        return name[:1].upper() + name[1:]
    return name


def dedupe_names(values) -> list[str]:
    out: list[str] = []
    seen = set()
    for raw in values:
        name = str(raw or "").strip()
        key = norm(name)
        if name and key and key not in seen:
            seen.add(key)
            out.append(name)
    return out


def load_entity() -> tuple[dict[str, dict], dict[str, str]]:
    data = read_json(ENTITY) if ENTITY.exists() else {}
    entities = data.get("entities") or {}
    by_norm: dict[str, dict] = {}
    for key, entry in entities.items():
        if not isinstance(entry, dict):
            continue
        name = entry.get("n") or key
        by_norm.setdefault(norm(name), entry)
        by_norm.setdefault(norm(key), entry)
    alias_map = {norm(k): norm(v) for k, v in (data.get("alias") or {}).items()}
    return by_norm, alias_map


def load_families() -> tuple[dict[str, dict], dict[str, dict], dict[str, list[str]]]:
    """Return (families_by_name, local_species, genera_by_family)."""
    families: dict[str, dict] = {}
    local: dict[str, dict] = {}
    genera: dict[str, list[str]] = {}
    for path in sorted((TAXA / "family").glob("*.json")):
        record = read_json(path)
        name = record.get("name") or ""
        if not name:
            continue
        families[name] = record
        genera[name] = [g.get("name") for g in (record.get("genera") or []) if g.get("name")]
        for row in record.get("species") or []:
            species_name = (row.get("name") or "").strip()
            if not species_name:
                continue
            key = norm(species_name)
            current = local.get(key)
            if current is None:
                local[key] = {
                    "name": species_name,
                    "family": name,
                    "row": row,
                    "names": {species_name},
                }
            else:
                current["names"].add(species_name)
                current["row"] = merge_row(current["row"], row)
    return families, local, genera


def merge_row(old: dict, new: dict) -> dict:
    """同一物种的拼写变体（连字符/空格）合并时取各计数最大值。"""
    merged = dict(old)
    for key, value in (new or {}).items():
        if isinstance(value, (int, float)):
            merged[key] = max(as_int(old.get(key)), as_int(value))
        elif key not in merged or merged.get(key) in (None, "", 0):
            merged[key] = value
    return merged


def load_msl41() -> dict[str, dict]:
    species: dict[str, dict] = {}
    if not PLANT_TAXA.exists():
        return species
    with PLANT_TAXA.open(encoding="utf-8", errors="replace") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            if (row.get("rank") or "").strip().lower() != "species":
                continue
            name = (row.get("species") or "").strip()
            if not name:
                continue
            species.setdefault(norm(name), {
                "name": name,
                "family": (row.get("family") or "").strip(),
                "genus": (row.get("genus") or "").strip(),
            })
    return species


def derive_genus(name: str, family: str, genera: dict[str, list[str]], entity: dict) -> str:
    for genus in sorted(genera.get(family, []), key=len, reverse=True):
        if name.lower().startswith(genus.lower() + " "):
            return genus
    value = (entity.get("g") or "").strip()
    if value and value.lower() not in {"unknown", "unassigned", "unclassified"}:
        return value
    return ""


def load_host_counts(species_keys: set[str], resolver) -> dict[str, Counter]:
    out: dict[str, Counter] = defaultdict(Counter)
    if not HOSTS.exists():
        return out
    pairs = (read_json(HOSTS).get("pairs") or [])
    for pair in pairs:
        if not isinstance(pair, (list, tuple)) or len(pair) < 3:
            continue
        key = resolver(pair[0])
        if not key or key not in species_keys:
            continue
        host = str(pair[1] or "").strip()
        if host:
            out[key][host] += as_int(pair[2])
    return out


def load_country_counts(species_keys: set[str], resolver) -> dict[str, Counter]:
    out: dict[str, Counter] = defaultdict(Counter)
    if not COUNTRIES.exists():
        return out
    for iso3, rows in (read_json(COUNTRIES) or {}).items():
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            key = resolver(row.get("virus"))
            if key and key in species_keys:
                out[key][iso3] += as_int(row.get("count"))
    return out


_BAD_TAXON = {"unknown", "unassigned", "unallocated", "unclassified", "n/a", "na", "none"}
_GROUP_ENTRY_RE = re.compile(r"\b(group|family|genus)\b", re.I)


def is_species_dpv(entry: dict) -> bool:
    """DPV 的 group / family / genus 页面不是单个物种，不能挂到种级页。"""
    species = str(entry.get("species") or "").strip()
    if not species or "#" in species:
        return False
    return not _GROUP_ENTRY_RE.search(species)


def dpv_index(entries: dict[str, dict]) -> dict[str, list[str]]:
    index: dict[str, list[str]] = defaultdict(list)
    for slug, entry in entries.items():
        if not is_species_dpv(entry):
            continue
        for name in [entry.get("species"), entry.get("acronym")] + list(entry.get("aliases") or []):
            key = norm(name)
            if key:
                index[key].append(slug)
    return index


def match_dpv(canonical: list[str], index: dict[str, list[str]],
              entries: dict[str, dict]) -> str:
    """只按物种正名（页名 / ICTV 双名 / NCBI 名）匹配 DPV。

    不再使用宽泛异名：本地 name_mapping 里同一个俗名可能挂到多个物种
    （如 "Potato virus A" 同时出现在 Caulimovirus puerariae 的别名里），
    会造成跨科误挂。DPV 自己的 aliases 已包含 ICTV 双名，正名匹配足够。
    """
    keys = {norm(name) for name in canonical if norm(name)}
    scored: dict[str, tuple[int, int]] = {}
    for key in keys:
        for slug in index.get(key, []):
            entry = entries[slug]
            rank = (len(entry.get("sections") or []), as_int(entry.get("dpv_no")))
            if slug not in scored or rank > scored[slug]:
                scored[slug] = rank
    if not scored:
        return ""
    return max(scored, key=scored.get)


def eppo_index(entries: dict[str, dict]) -> dict[str, list[str]]:
    index: dict[str, list[str]] = defaultdict(list)
    for code, entry in entries.items():
        for name in [entry.get("name")] + list(entry.get("other_names") or []):
            key = norm(name)
            if key:
                index[key].append(code)
    return index


def _eppo_taxa_ok(entry: dict, family: str, genus: str) -> bool:
    position = str(entry.get("taxonomic_position") or "").lower()
    if family and family.lower() not in {"unassigned", "unclassified"}:
        if family.lower() not in position:
            return False
    if genus and genus.lower() not in position:
        return False
    return True


def match_eppo(canonical: list[str], synonyms: list[str],
               index: dict[str, list[str]], entries: dict[str, dict],
               family: str, genus: str) -> tuple[str, list[str]]:
    """EPPO datasheet 匹配：正名精确 > 正名+株系前缀 > 异名（需科属一致）。"""
    canonical_keys = {norm(name) for name in canonical if norm(name)}
    exact: list[str] = []
    for key in canonical_keys:
        exact.extend(index.get(key, []))
    if exact:
        return max(exact, key=lambda c: len(entries[c].get("sections") or [])), exact

    # "Potato virus Y tuber necrosis strain" -> "Potato virus Y"
    fuzzy: list[str] = []
    for name in canonical:
        key = norm(name)
        if not key:
            continue
        for candidate, codes in index.items():
            if not candidate.startswith(key + " "):
                continue
            tail = candidate[len(key):].strip()
            if not re.search(r"\b(strain|isolate|variant|strain|pathotype)\b", tail):
                continue
            fuzzy.extend(code for code in codes
                         if _eppo_taxa_ok(entries[code], family, genus))
    if fuzzy:
        return max(fuzzy, key=lambda c: len(entries[c].get("sections") or [])), fuzzy

    broad: list[str] = []
    for name in synonyms:
        key = norm(name)
        if not key:
            continue
        for code in index.get(key, []):
            if _eppo_taxa_ok(entries[code], family, genus):
                broad.append(code)
    if broad:
        return max(broad, key=lambda c: len(entries[c].get("sections") or [])), broad
    return "", []


def public_url(name: str, base: str) -> str:
    return base + quote(str(name), safe="")


def build(dry_run: bool = False) -> dict:
    families, local, genera = load_families()
    msl41 = load_msl41()
    entity_by_norm, entity_alias = load_entity()
    _aliases_by_canon, canon_by_alias = load_aliases()
    names_by_ictv, names_by_common, abbr_ictv, abbr_common, count_ictv, count_common = \
        load_name_mapping()
    pairs_ictv_to_ncbi, pairs_ncbi_to_ictv = load_pair_maps()
    dpv_entries = (read_json(DPV).get("entries") or {}) if DPV.exists() else {}
    dpv_by_name = dpv_index(dpv_entries)
    dpv_same_species: dict[str, list[str]] = defaultdict(list)
    for slug, entry in dpv_entries.items():
        if is_species_dpv(entry):
            dpv_same_species[norm(entry.get("species"))].append(slug)
    eppo_entries = (read_json(EPPO).get("entries") or {}) if EPPO.exists() else {}
    eppo_by_name = eppo_index(eppo_entries)
    eppo_levels: dict[str, str] = {}
    if EPPO_TREE.exists():
        for node in (read_json(EPPO_TREE).get("nodes") or []):
            code = node.get("eppocode")
            if code:
                eppo_levels[code] = node.get("level") or ""

    # 物种集合 = 本地记录物种 ∪ MSL41 物种
    species: dict[str, dict] = {}
    for key, item in local.items():
        family = item["family"]
        record = families.get(family) or {}
        species[key] = {
            "name": item["name"],
            "family": family,
            "row": item["row"],
            "names": set(item["names"]),
            "msl41": key in msl41,
            "lineage": dict(record.get("lineage") or {}),
            "genome_group": record.get("genome_group") or "",
            "provisional": bool(record.get("provisional")),
            "base_family": record.get("base_family") or "",
        }
    for key, item in msl41.items():
        if key in species:
            species[key]["msl41"] = True
            if not species[key]["family"]:
                species[key]["family"] = item["family"]
            continue
        family = item["family"]
        record = families.get(family) or {}
        species[key] = {
            "name": item["name"],
            "family": family,
            "row": None,
            "names": {item["name"]},
            "msl41": True,
            "lineage": dict(record.get("lineage") or {}),
            "genome_group": record.get("genome_group") or "",
            "provisional": bool(record.get("provisional")),
            "base_family": record.get("base_family") or "",
        }

    keys = set(species)

    def resolve_key(value) -> str:
        key = norm(value)
        if not key:
            return ""
        if key in keys:
            return key
        target = entity_alias.get(key)
        if target and target in keys:
            return target
        for canon in canon_by_alias.get(key, ()):  # 老名/缩写 -> 规范名
            canon_key = norm(canon)
            if canon_key in keys:
                return canon_key
        return ""

    host_counts = load_host_counts(keys, resolve_key)
    country_counts = load_country_counts(keys, resolve_key)

    if not dry_run:
        OUT.mkdir(parents=True, exist_ok=True)

    used_slugs: dict[str, str] = {}
    index_rows = []
    stats = Counter()
    dpv_matched = 0
    dpv_used_slugs: set[str] = set()
    dpv_page_by_slug: dict[str, tuple[str, str]] = {}
    eppo_used_codes: set[str] = set()
    eppo_page_by_code: dict[str, tuple[str, str]] = {}

    for key in sorted(species):
        item = species[key]
        name = item["name"]
        family = item["family"]
        record = families.get(family) or {}
        entity = entity_by_norm.get(key) or {}
        row = item["row"] or {}
        genus = derive_genus(name, family, genera, entity)

        # 异名：本地拼写变体 + entity aliases + name_mapping（保留原始写法）
        synonyms: set[str] = set(item["names"])
        for value in entity.get("a") or []:
            if value:
                synonyms.add(str(value))
        synonyms.update(names_by_ictv.get(key, set()))
        synonyms.update(names_by_common.get(key, set()))

        # ICTV / NCBI 双名：name_mapping 为主，crosswalk/Ref.Info 兜底。
        ictv_candidates = (set(names_by_common.get(key, set())) |
                           set(pairs_ncbi_to_ictv.get(key, set())))
        ncbi_candidates = (set(names_by_ictv.get(key, set())) |
                           set(pairs_ictv_to_ncbi.get(key, set())))
        # entity aliases 里常有更规范的写法（"Potato virus X" vs "potato virus X"）
        for value in entity.get("a") or []:
            value = str(value or "").strip()
            if not value:
                continue
            if looks_binomial(value):
                ictv_candidates.add(value)
            elif re.search(r"(virus|viroid|satellite|associated)", value, re.I):
                ncbi_candidates.add(value)
        in_ictv = key in names_by_ictv or key in pairs_ictv_to_ncbi
        in_ncbi = key in names_by_common or key in pairs_ncbi_to_ictv
        if in_ictv and not in_ncbi:
            role = "ictv"
        elif in_ncbi and not in_ictv:
            role = "ncbi"
        elif in_ictv and in_ncbi:
            role = "ictv" if looks_binomial(name) else (
                "ncbi" if re.search(r"\bvirus\b", name, re.I) else "ictv")
        else:
            role = ""
        ictv_name = name if (role == "ictv" or (not role and looks_binomial(name))) else ""
        ncbi_name = name if (role == "ncbi" or (not role and not looks_binomial(name))) else ""
        if not ictv_name:
            ictv_name = choose_name(ictv_candidates, "ictv", keys, key,
                                    count_common.get(key, {}))
        if not ncbi_name:
            ncbi_name = choose_name(ncbi_candidates, "ncbi", keys, key,
                                    count_ictv.get(key, {}))
        ictv_name = display_case(ictv_name)
        ncbi_name = display_case(ncbi_name)
        if ictv_name and ncbi_name and norm(ictv_name) == norm(ncbi_name):
            # 两个角色指向同一个名字时只保留 ICTV 一侧
            ncbi_name = ""
        synonyms.update(ictv_candidates)
        synonyms.update(ncbi_candidates)
        synonyms = {s for s in synonyms if norm(s) and norm(s) != key}

        slug = slugify(name)
        if slug in used_slugs and used_slugs[slug] != key:
            slug = slug + "-" + str(len(used_slugs) + 1)
        used_slugs[slug] = key

        dpv_slug = match_dpv([name, ictv_name, ncbi_name], dpv_by_name, dpv_entries)
        dpv_entry = dpv_entries.get(dpv_slug) if dpv_slug else None
        if dpv_entry:
            dpv_matched += 1
            dpv_used_slugs.add(dpv_slug)
            dpv_page_by_slug.setdefault(dpv_slug, (name, slug))
            for value in [dpv_entry.get("species"), dpv_entry.get("acronym")] + list(
                    dpv_entry.get("aliases") or []):
                if value and norm(value) != key:
                    synonyms.add(str(value))

        eppo_code, eppo_candidates = match_eppo(
            [name, ictv_name, ncbi_name], sorted(synonyms), eppo_by_name,
            eppo_entries, family, genus)
        eppo_entry = eppo_entries.get(eppo_code) if eppo_code else None
        if eppo_entry:
            eppo_used_codes.add(eppo_code)
            eppo_page_by_code.setdefault(eppo_code, (name, slug))
            for value in [eppo_entry.get("name")] + list(eppo_entry.get("other_names") or []):
                if value and norm(value) != key:
                    synonyms.add(str(value))

        # 同一异名的不同大小写/标点写法只保留最“像正式名”的一个。
        deduped: dict[str, str] = {}
        for value in synonyms:
            synonym_key = norm(value)
            if not synonym_key:
                continue
            old = deduped.get(synonym_key)
            if old is None or (sum(ch.isupper() for ch in value),
                               len(value)) > (sum(ch.isupper() for ch in old), len(old)):
                deduped[synonym_key] = value
        synonyms = set(deduped.values())

        # 计数：entity 覆盖更全（含照片/文献/法规/疫情），本地 row 兜底
        def pick(entity_key: str, row_key: str) -> int:
            value = as_int(entity.get(entity_key))
            return value if value else as_int(row.get(row_key))

        counts = {
            "records": pick("nf", "records"),
            "complete": pick("nc", "complete"),
            "refseq": as_int(row.get("refseq")),
            "hosts": pick("hc", "hosts"),
            "countries": pick("nco", "countries"),
            "vectors": as_int(entity.get("nv")),
            "primers": pick("np", "primers"),
            "structures": pick("ns", "structures"),
            "photos": as_int(entity.get("nph")),
            "papers": as_int(entity.get("npa")),
            "symptom": 1 if (as_int(entity.get("sy")) or as_int(row.get("symptom"))) else 0,
            "evidence": pick("ev", "evidence"),
            "regulation": as_int(entity.get("rg")),
            "outbreaks": as_int(entity.get("no")),
        }

        top_hosts = [{"name": host, "count": count}
                     for host, count in host_counts.get(key, Counter()).most_common(MAX_TOP)]
        if not top_hosts:
            top_hosts = [{"name": host, "count": 0} for host in (entity.get("hx") or [])[:MAX_TOP]]
        top_countries = [{"iso3": iso3, "count": count}
                         for iso3, count in country_counts.get(key, Counter()).most_common(MAX_TOP)]
        if not top_countries:
            top_countries = [{"iso3": iso3, "count": 0}
                             for iso3 in (entity.get("ct") or [])[:MAX_TOP]]

        lineage = dict(item["lineage"])
        if genus:
            lineage["genus"] = genus
        lineage["species"] = name

        links = {
            "virus360": public_url(name, "/virus360/?q="),
            "knowledge": public_url(name, "/knowledge/?q="),
        }
        if counts["primers"]:
            links["primers"] = public_url(name, "/primers/?q=")
        if counts["photos"]:
            links["photos"] = public_url(name, "/photos/?q=")
        if counts["structures"]:
            links["structures"] = public_url(name, "/structures3d/atlas/?q=")
        if dpv_entry and dpv_entry.get("url"):
            links["dpv"] = dpv_entry["url"]
        if eppo_entry and eppo_entry.get("url"):
            links["eppo"] = eppo_entry["url"]

        dpv_payload = None
        if dpv_entry:
            figures = []
            for fig in dpv_entry.get("figures") or []:
                filename = str(fig.get("file") or "").strip()
                if not filename or not (DPV_IMG / filename).exists():
                    continue
                figures.append({"file": filename, "caption": fig.get("caption") or ""})
            dpv_payload = {
                "slug": dpv_slug,
                "dpv_no": dpv_entry.get("dpv_no") or "",
                "date": dpv_entry.get("date") or "",
                "authors": dpv_entry.get("authors") or "",
                "acronym": dpv_entry.get("acronym") or "",
                "url": dpv_entry.get("url") or "",
                "sections": [
                    {"title": s.get("title") or "", "text": s.get("text") or ""}
                    for s in (dpv_entry.get("sections") or []) if s.get("text")
                ],
                "figures": figures,
                "references": list(dpv_entry.get("references") or []),
                "alternates": [
                    {
                        "slug": alt_slug,
                        "dpv_no": dpv_entries[alt_slug].get("dpv_no") or "",
                        "date": dpv_entries[alt_slug].get("date") or "",
                        "url": dpv_entries[alt_slug].get("url") or "",
                    }
                    for alt_slug in sorted(
                        dpv_same_species.get(norm(dpv_entry.get("species")), []))
                    if alt_slug != dpv_slug
                ],
            }

        eppo_payload = None
        if eppo_entry:
            eppo_payload = {
                "code": eppo_entry.get("code") or eppo_code,
                "name": eppo_entry.get("name") or "",
                "taxonomic_position": eppo_entry.get("taxonomic_position") or "",
                "other_names": list(eppo_entry.get("other_names") or [])[:20],
                "url": eppo_entry.get("url") or "",
                "sections": [
                    {"title": s.get("title") or "", "html": s.get("html") or ""}
                    for s in (eppo_entry.get("sections") or [])
                    if s.get("html") and s.get("title") not in ("REFERENCES", "ACKNOWLEDGEMENTS")
                ],
                "references_count": eppo_entry.get("references_count") or 0,
                "alternates": [
                    {"code": code, "name": eppo_entries[code].get("name") or "",
                     "url": eppo_entries[code].get("url") or ""}
                    for code in sorted(set(eppo_candidates))
                    if code != eppo_code
                ],
            }

        synonyms_sorted = sorted(synonyms, key=lambda s: (len(s), s.lower()))[:MAX_SYNONYMS]

        abbr = (abbr_ictv.get(norm(ictv_name)) or abbr_common.get(norm(ncbi_name)) or
                ((dpv_entry or {}).get("acronym") or ""))
        if not abbr:
            for candidate in entity.get("a") or []:
                candidate = str(candidate or "").strip()
                if (re.fullmatch(r"[A-Za-z][A-Za-z0-9-]{1,11}", candidate) and
                        sum(1 for ch in candidate if ch.isupper()) >= 2):
                    abbr = candidate
                    break
        ictv_all = dedupe_names([ictv_name] + sorted(ictv_candidates))
        ncbi_all = dedupe_names([ncbi_name] + sorted(ncbi_candidates))

        host_source = (row.get("host_source") or "").strip()
        if not host_source and item["msl41"]:
            host_source = "ictv"
        page = {
            "name": name,
            "slug": slug,
            "rank": "species",
            "family": family,
            "family_slug": slugify(family) if family else "",
            "genus": genus,
            "genus_slug": slugify(genus) if genus else "",
            "host_source": host_source,
            "lineage": lineage,
            "genome_group": item["genome_group"],
            "msl41": item["msl41"],
            "provisional": item["provisional"],
            "base_family": item["base_family"],
            "names": {
                "ictv": ictv_name,
                "ncbi": ncbi_name,
                "abbr": abbr,
                "ictv_all": ictv_all[:8],
                "ncbi_all": ncbi_all[:8],
            },
            "synonyms": synonyms_sorted,
            "counts": counts,
            "top_hosts": top_hosts,
            "top_countries": top_countries,
            "dpv": dpv_payload,
            "eppo": eppo_payload,
            "links": links,
            "sources": [
                {"name": "DPVweb — Descriptions of Plant Viruses",
                 "url": dpv_entry.get("url") if dpv_entry else "https://www.dpvweb.net/",
                 "license": "本地镜像 · 引用原作者/DPV 编号"},
                {"name": "EPPO Global Database datasheet",
                 "url": eppo_entry.get("url") if eppo_entry else "https://gd.eppo.int/datasheets/",
                 "license": "EPPO datasheet · 引用 EPPO"},
                {"name": "ICTV MSL41 植物病毒分类",
                 "url": "https://ictv.global/msl", "license": "CC BY 4.0"},
                {"name": "Plant Virus DB 本地快照", "url": "", "license": "本站数据"},
            ],
        }

        stats["pages"] += 1
        stats["msl41"] += 1 if item["msl41"] else 0
        stats["with_genus"] += 1 if genus else 0
        stats["with_dpv"] += 1 if dpv_payload else 0
        stats["with_eppo"] += 1 if eppo_payload else 0
        stats["with_records"] += 1 if counts["records"] else 0
        stats["with_ictv"] += 1 if ictv_name else 0
        stats["with_ncbi"] += 1 if ncbi_name else 0
        stats["with_both_names"] += 1 if (ictv_name and ncbi_name) else 0

        if not dry_run:
            path = OUT / (slug + ".json")
            path.write_text(
                json.dumps(page, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8")

        index_rows.append({
            "name": name,
            "slug": slug,
            "family": family,
            "genus": genus,
            "host_source": host_source,
            "ictv": ictv_name,
            "ncbi": ncbi_name,
            "abbr": abbr,
            "msl41": 1 if item["msl41"] else 0,
            "dpv": 1 if dpv_payload else 0,
            "eppo": 1 if eppo_payload else 0,
            "records": counts["records"],
            "aliases": synonyms_sorted[:MAX_INDEX_ALIASES],
        })

    dpv_species_entries = {s: e for s, e in dpv_entries.items() if is_species_dpv(e)}
    dpv_matched_names = {norm(dpv_entries[s].get("species")) for s in dpv_used_slugs}
    dpv_all_names = {norm(e.get("species")) for e in dpv_species_entries.values()}
    dpv_unmatched_names = dpv_all_names - dpv_matched_names
    stats["dpv_entries"] = len(dpv_entries)
    stats["dpv_species_entries"] = len(dpv_species_entries)
    stats["dpv_species_names"] = len(dpv_all_names)
    stats["dpv_entries_used"] = len(dpv_used_slugs)
    stats["dpv_species_matched"] = len(dpv_matched_names)
    stats["dpv_species_unmatched"] = len(dpv_unmatched_names)

    stats["eppo_codes"] = len(eppo_entries)
    stats["eppo_codes_used"] = len(eppo_used_codes)
    stats["eppo_unmatched"] = len(eppo_entries) - len(eppo_used_codes)

    if not dry_run:
        alternate_count = 0
        with (TAXA / "dpv_coverage.tsv").open("w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh, delimiter="\t", lineterminator="\n")
            writer.writerow(["dpv_slug", "dpv_no", "dpv_species", "dpv_family",
                             "dpv_genus", "status", "page_name", "page_slug"])
            for dpv_key in sorted(dpv_entries):
                entry = dpv_entries[dpv_key]
                if not is_species_dpv(entry):
                    status, page_name, page_slug = "non_species", "", ""
                elif dpv_key in dpv_page_by_slug:
                    status = "matched"
                    page_name, page_slug = dpv_page_by_slug[dpv_key]
                elif norm(entry.get("species")) in dpv_matched_names:
                    # 同物种的第二个 DPV 编号（如 TMV #151 vs #370），保留为备用版本
                    status, page_name, page_slug = "alternate", "", ""
                    alternate_count += 1
                else:
                    status, page_name, page_slug = "unmatched", "", ""
                writer.writerow([
                    dpv_key, entry.get("dpv_no") or "", entry.get("species") or "",
                    entry.get("family") or "", entry.get("genus") or "",
                    status, page_name, page_slug,
                ])
        stats["dpv_alternate_entries"] = alternate_count

        with (TAXA / "eppo_coverage.tsv").open("w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh, delimiter="\t", lineterminator="\n")
            writer.writerow(["eppo_code", "eppo_name", "level", "taxonomic_position",
                             "status", "page_name", "page_slug"])
            for code in sorted(eppo_entries):
                entry = eppo_entries[code]
                if code in eppo_page_by_code:
                    status = "matched"
                    page_name, page_slug = eppo_page_by_code[code]
                else:
                    status, page_name, page_slug = "unmatched", "", ""
                writer.writerow([
                    code, entry.get("name") or "", eppo_levels.get(code, ""),
                    entry.get("taxonomic_position") or "", status, page_name, page_slug,
                ])

    index_payload = {
        "meta": {
            "generated_at": date.today().isoformat(),
            "count": len(index_rows),
            "msl41": stats["msl41"],
            "with_dpv": stats["with_dpv"],
            "with_records": stats["with_records"],
            "with_genus": stats["with_genus"],
            "with_ictv": stats["with_ictv"],
            "with_ncbi": stats["with_ncbi"],
            "with_both_names": stats["with_both_names"],
            "with_eppo": stats["with_eppo"],
            "eppo_codes": stats["eppo_codes"],
            "eppo_codes_used": stats["eppo_codes_used"],
            "eppo_unmatched": stats["eppo_unmatched"],
            "eppo_coverage_tsv": "eppo_coverage.tsv",
            "dpv_entries": stats["dpv_entries"],
            "dpv_species_entries": stats["dpv_species_entries"],
            "dpv_species_names": stats["dpv_species_names"],
            "dpv_pages": stats["with_dpv"],
            "dpv_entries_used": stats["dpv_entries_used"],
            "dpv_species_matched": stats["dpv_species_matched"],
            "dpv_species_unmatched": stats["dpv_species_unmatched"],
            "dpv_alternate_entries": stats.get("dpv_alternate_entries", 0),
            "dpv_coverage_tsv": "dpv_coverage.tsv",
            "dpv_source": str(DPV.relative_to(ROOT)).replace("\\", "/"),
            "note": ("DPV 全文来自本地镜像；DPV 站点不可达时仍可阅读。"
                     "种级页面 = 本地记录物种 ∪ ICTV MSL41 物种。"
                     "names.ictv / names.ncbi 为双名对照。"),
        },
        "species": index_rows,
    }
    if not dry_run:
        (TAXA / "species_index.json").write_text(
            json.dumps(index_payload, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8")

        # 追加 by_name（?taxon= 深链）；先用主索引恢复科属条目，
        # 再追加种级，避免历史运行留下的种级同名条目覆盖科属。
        index = read_json(INDEX) if INDEX.exists() else {"taxa": []}
        by_name = read_json(BY_NAME) if BY_NAME.exists() else {}
        for taxon in index.get("taxa") or []:
            by_name[norm(taxon["name"])] = {
                "rank": taxon["rank"], "slug": taxon["slug"], "name": taxon["name"],
            }
        species_by_name = 0
        for row in index_rows:
            key = norm(row["name"])
            existing = by_name.get(key)
            # 有 4 条本地记录直接用科/属名当“物种名”（Partitiviridae、Tobamovirus 等），
            # 不能让种级条目覆盖真正的科/属索引。
            if existing and existing.get("rank") in ("family", "genus"):
                continue
            by_name[key] = {
                "rank": "species", "slug": row["slug"],
                "name": row["name"], "family": row["family"],
            }
            species_by_name += 1
        BY_NAME.write_text(json.dumps(by_name, ensure_ascii=False, indent=1), encoding="utf-8")

        # 在 index.json meta 里记录种级页规模（不把 5,500 条塞进主索引）
        if index.get("taxa"):
            meta = index.setdefault("meta", {})
            meta["species_pages"] = stats["pages"]
            meta["species_pages_with_dpv"] = stats["with_dpv"]
            meta["species_pages_msl41"] = stats["msl41"]
            meta["species_by_name"] = species_by_name
            INDEX.write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")

    print("species pages: %d (MSL41 %d, DPV %d, 有本地记录 %d, 有属名 %d)" % (
        stats["pages"], stats["msl41"], stats["with_dpv"],
        stats["with_records"], stats["with_genus"]))
    print("names: ICTV %d / NCBI %d / 双名都有 %d" % (
        stats["with_ictv"], stats["with_ncbi"], stats["with_both_names"]))
    print("EPPO: codes %d -> %d pages / %d codes used (%d unmatched)" % (
        stats["eppo_codes"], stats["with_eppo"], stats["eppo_codes_used"],
        stats["eppo_unmatched"]))
    print("DPV: entries %d (%d species-level, %d unique names) -> %d pages / %d entries used; "
          "%d species unmatched, %d alternate numbers" % (
              stats["dpv_entries"], stats["dpv_species_entries"],
              stats["dpv_species_names"], stats["with_dpv"],
              stats["dpv_entries_used"], stats["dpv_species_unmatched"],
              stats.get("dpv_alternate_entries", 0)))
    if dpv_matched != stats["with_dpv"]:
        print("warning: DPV matched twice? %d vs %d" % (dpv_matched, stats["with_dpv"]))
    return {"stats": dict(stats), "dpv_matched": dpv_matched}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="只统计，不写文件")
    args = parser.parse_args()
    build(dry_run=args.dry_run)


if __name__ == "__main__":
    main()
