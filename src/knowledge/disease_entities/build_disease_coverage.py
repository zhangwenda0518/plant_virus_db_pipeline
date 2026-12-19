#!/usr/bin/env python3
"""Disease-layer coverage audit over the ICTV plant-virus species universe.

Question
--------
Which plant-virus species already carry a disease name in the local
disease-entity layer (``data/site/disease_index.json``), and which do not?
The result is a per-family / per-genus coverage table plus an actionable
gap list ordered by GenBank record volume.

Scope (no guessing)
-------------------
* The species universe is *ICTV* species from ``src/web/site/phylo/data/MSL41_species.tsv``
  (17,554 species) whose VMR ``Host source`` contains ``plants``
  (``data/site/VMR_MSL41.txt``).  A species qualifies when *any* isolate row
  reports a plant host source.
* If a species had no host-source row at all, the crosswalk
  ``In_strict_baseline=1`` flag or the ``Plant_Virus_Full.Info.tsv`` species
  set would supplement it; in the current snapshot every MSL41 species has a
  host-source row, so the supplement contributes 0 species (recorded in the
  output).
* The sensitivity universe (not the headline denominators) is the union of
  the strict set with every species label used by the sequence tables
  (Full/Ref Info).  Those extra labels are mostly legacy NCBI names that are
  not ICTV species; the count is reported so the 5.1k-5.3k "database species"
  figures can be reconciled with the 2.8k ICTV-valid plant-host set.

Name resolution (exact first, then a fixed set of suffix rules)
---------------------------------------------------------------
Alias keys come from authoritative columns only:
  * MSL41 species names,
  * VMR ``Virus name(s)`` synonyms,
  * crosswalk ``NCBI_Names``,
  * Ref.Info ``Virus name(s)``.
Resolution order per disease name:
  1. case-insensitive exact alias;
  2. strip a trailing ``[...]`` isolate descriptor;
  3. strip a trailing ``strain ...``;
  4. strip a trailing `` - ...`` strain separator;
  5. strip a trailing ``-<suffix>`` when the remaining base still ends in
     ``virus``/``viroid`` (e.g. ``... virus-Panipat 4``);
  6. strip a trailing all-caps isolate code (``-PAV``, ``-SYM``);
  7. strip a trailing numeric isolate string (``4469-4/CHN/2004``).
A variant is accepted only when its base is itself a known alias and maps to
exactly one species.  Ambiguous aliases are skipped and counted, never
resolved by preference.

Outputs
-------
``data/site/disease_coverage.json``   machine-readable coverage + gap list
``src/knowledge/disease_entities/DISEASE_GAP.md`` short human report (<= 3 pages)

Usage
-----
    python src/knowledge/disease_entities/build_disease_coverage.py
    python src/knowledge/disease_entities/build_disease_coverage.py --print-only

No network access, no repository writes outside the two output files.
"""

from __future__ import annotations

import argparse
import collections
import csv
import datetime as _dt
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1].parent.parent

MSL41_SPECIES = REPO_ROOT / "src/web/site/phylo/data/MSL41_species.tsv"
VMR_MSL41 = REPO_ROOT / "data/site/VMR_MSL41.txt"
CROSSWALK = REPO_ROOT / "data/site/plant_virus_taxonomy_crosswalk.tsv"
FULL_INFO = REPO_ROOT / "data/site/Plant_Virus_Full.Info.tsv"
REF_INFO = REPO_ROOT / "data/site/Plant_Virus_Ref.Info.tsv"
COVERAGE_MATRIX = REPO_ROOT / "data/site/coverage_matrix.json"
DISEASE_INDEX = REPO_ROOT / "data/site/disease_index.json"
SCOPED_INDEX = REPO_ROOT / "data/site/disease_index_scoped.json"

OUT_JSON = REPO_ROOT / "data/site/disease_coverage.json"
OUT_MD = REPO_ROOT / "src/knowledge/disease_entities/DISEASE_GAP.md"

WS_RE = re.compile(r"\s+")
BRACKET_RE = re.compile(r"\s*\[[^\]]*\]\s*$")
STRAIN_RE = re.compile(r"\s+strain\s+.*$", re.IGNORECASE)
SPACE_HYPHEN_RE = re.compile(r"\s+[-\u2013]\s+.*$")
HYPHEN_SUFFIX_RE = re.compile(r"-(?=[A-Za-z0-9])[^-\s]*(?:\s+[^-\s]+)*$")
CAPS_CODE_RE = re.compile(r"[-\u2013][A-Z][A-Z0-9]{1,9}$")
NUMERIC_SUFFIX_RE = re.compile(r"\s+\d[\w./:-]*(?:\s+[\w./:-]+)*$")

GENOME_ORDER = [
    "dsDNA",
    "ssDNA",
    "ssDNA(+)",
    "ssDNA(-)",
    "ssDNA(+/-)",
    "dsRNA",
    "ssRNA",
    "ssRNA(+)",
    "ssRNA(-)",
    "ssRNA(+/-)",
    "ssRNA-RT",
    "dsDNA-RT",
]


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------
def norm_space(value: str) -> str:
    return WS_RE.sub(" ", (value or "").strip())


def norm_key(value: str) -> str:
    return norm_space(value).lower()


def _int(value: object, default: int = 0) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _pct(numerator: int, denominator: int) -> float:
    if not denominator:
        return 0.0
    return round(100.0 * numerator / denominator, 2)


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_tsv(path: Path) -> Iterable[Dict[str, str]]:
    csv.field_size_limit(1 << 30)
    with path.open("r", encoding="utf-8", errors="replace", newline="") as handle:
        yield from csv.DictReader(handle, delimiter="\t")


# --------------------------------------------------------------------------
# loaders
# --------------------------------------------------------------------------
def load_msl_species() -> Dict[str, Dict[str, str]]:
    """Species -> lineage row (Realm..Genus, Genome)."""
    species: Dict[str, Dict[str, str]] = {}
    for row in read_tsv(MSL41_SPECIES):
        name = norm_space(row.get("Species", ""))
        if not name:
            continue
        species[name] = {
            "realm": norm_space(row.get("Realm", "")),
            "kingdom": norm_space(row.get("Kingdom", "")),
            "phylum": norm_space(row.get("Phylum", "")),
            "class": norm_space(row.get("Class", "")),
            "order": norm_space(row.get("Order", "")),
            "family": norm_space(row.get("Family", "")),
            "genus": norm_space(row.get("Genus", "")),
            "genome": norm_space(row.get("Genome", "")),
            "ictv_id": norm_space(row.get("ICTV_ID", "")),
        }
    return species


def load_vmr_host_sources() -> Tuple[Dict[str, Set[str]], int]:
    """Species -> set of host-source strings; also return row count."""
    hosts: Dict[str, Set[str]] = collections.defaultdict(set)
    rows = 0
    for row in read_tsv(VMR_MSL41):
        rows += 1
        name = norm_space(row.get("Species", ""))
        if name:
            hosts[name].add(norm_space(row.get("Host source", "")))
    return dict(hosts), rows


def load_crosswalk() -> Dict[str, Dict[str, object]]:
    out: Dict[str, Dict[str, object]] = {}
    for row in read_tsv(CROSSWALK):
        name = norm_space(row.get("Species_ICTV", ""))
        if not name:
            continue
        ncbi_names = [
            norm_space(x) for x in (row.get("NCBI_Names") or "").split(";")
        ]
        out[name] = {
            "family": norm_space(row.get("Family", "")),
            "genus": norm_space(row.get("Genus", "")),
            "genome": norm_space(row.get("Genome", "")),
            "host_source": norm_space(row.get("VMR_Host_source", "")),
            "strict": norm_space(row.get("In_strict_baseline", "")) == "1",
            "full_records": _int(row.get("Full_records")),
            "ref_records": _int(row.get("Ref_records")),
            "complete_records": _int(row.get("Complete_records")),
            "ncbi_names": [x for x in ncbi_names if x],
        }
    return out


def stream_full_info() -> Tuple[Dict[str, int], Dict[str, str], int, int]:
    """Count Full.Info rows per Species_ICTV; keep family for label species."""
    counts: Dict[str, int] = collections.Counter()
    family: Dict[str, str] = {}
    rows = 0
    blank = 0
    for row in read_tsv(FULL_INFO):
        rows += 1
        name = norm_space(row.get("Species_ICTV", ""))
        if not name:
            blank += 1
            continue
        counts[name] += 1
        if name not in family:
            family[name] = norm_space(row.get("Family", ""))
    return dict(counts), family, rows, blank


def load_ref_species() -> Set[str]:
    species: Set[str] = set()
    for row in read_tsv(REF_INFO):
        name = norm_space(row.get("Species_ICTV", ""))
        if name:
            species.add(name)
    return species


def load_coverage_matrix() -> Dict[str, Dict[str, object]]:
    """Per-species primer/photo/symptom flags produced by src/tools/coverage_audit."""
    if not COVERAGE_MATRIX.exists():
        return {}
    with COVERAGE_MATRIX.open("r", encoding="utf-8") as handle:
        rows = json.load(handle)
    out: Dict[str, Dict[str, object]] = {}
    for row in rows:
        name = norm_space(str(row.get("ictv_name", "")))
        if not name:
            continue
        out[name] = {
            "primers_count": _int(row.get("primers_count")),
            "has_primer": _int(row.get("primers_count")) > 0,
            "has_photo": bool(_int(row.get("has_photo"))),
            "photos_count": _int(row.get("photos_count")),
            "has_symptom": bool(_int(row.get("has_symptom"))),
            "ref_records": _int(row.get("ref_records")),
            "n_full": _int(row.get("n_full")),
        }
    return out


# --------------------------------------------------------------------------
# alias map and resolution
# --------------------------------------------------------------------------
class AliasMap:
    """Lower-cased virus-name key -> set of species labels."""

    def __init__(self) -> None:
        self._map: Dict[str, Set[str]] = collections.defaultdict(set)
        self.source_counts: Dict[str, int] = collections.Counter()

    def add(self, alias: str, species: str, source: str) -> None:
        key = norm_key(alias)
        species = norm_space(species)
        if not key or not species:
            return
        self._map[key].add(species)
        self.source_counts[source] += 1

    def get(self, key: str) -> Optional[Set[str]]:
        return self._map.get(key)

    def __len__(self) -> int:
        return len(self._map)

    @property
    def ambiguous_keys(self) -> List[str]:
        return sorted(k for k, v in self._map.items() if len(v) > 1)


def build_alias_map(
    msl: Dict[str, Dict[str, str]],
    crosswalk: Dict[str, Dict[str, object]],
) -> AliasMap:
    aliases = AliasMap()
    for name in msl:
        aliases.add(name, name, "msl41_species")

    for row in read_tsv(VMR_MSL41):
        species = norm_space(row.get("Species", ""))
        if not species:
            continue
        for synonym in (row.get("Virus name(s)") or "").split(";"):
            aliases.add(synonym, species, "vmr_synonym")

    for species, info in crosswalk.items():
        for synonym in info.get("ncbi_names", []) or []:
            aliases.add(str(synonym), species, "crosswalk_ncbi")

    for row in read_tsv(REF_INFO):
        species = norm_space(row.get("Species_ICTV", ""))
        if not species:
            continue
        for synonym in (row.get("Virus name(s)") or "").split(";"):
            aliases.add(synonym, species, "ref_synonym")
    return aliases


def name_variants(name: str) -> List[str]:
    """Conservative suffix variants; order matters (most specific first)."""
    variants: List[str] = []

    def push(value: str) -> None:
        value = norm_space(value)
        if value and value not in variants:
            variants.append(value)

    base = norm_space(name)
    push(BRACKET_RE.sub("", base))
    push(STRAIN_RE.sub("", base))
    push(SPACE_HYPHEN_RE.sub("", base))

    for candidate in list(variants):
        stripped = HYPHEN_SUFFIX_RE.sub("", candidate)
        if stripped != candidate and re.search(r"\b(?:virus|viroid)$", stripped, re.IGNORECASE):
            push(stripped)

    for candidate in [base] + variants:
        code = CAPS_CODE_RE.sub("", candidate)
        if code != candidate:
            push(code)
        numeric = NUMERIC_SUFFIX_RE.sub("", candidate)
        if numeric != candidate and re.search(r"\b(?:virus|viroid)$", numeric, re.IGNORECASE):
            push(numeric)
    return variants


def resolve_name(
    name: str, aliases: AliasMap
) -> Tuple[Optional[str], str]:
    """Return (species, how) where how in {exact, variant, ambiguous, unmatched}."""
    key = norm_key(name)
    hit = aliases.get(key)
    if hit:
        return (next(iter(hit)), "exact") if len(hit) == 1 else (None, "ambiguous")
    for variant in name_variants(name):
        vkey = norm_key(variant)
        if vkey == key:
            continue
        hit = aliases.get(vkey)
        if hit:
            if len(hit) == 1:
                return next(iter(hit)), "variant"
            return None, "ambiguous"
    return None, "unmatched"


# --------------------------------------------------------------------------
# disease index
# --------------------------------------------------------------------------
def load_diseases() -> Tuple[List[Dict[str, object]], str, Dict[str, object], bool]:
    """Load the scoped index when present, else the raw index."""
    scoped = SCOPED_INDEX.exists()
    path = SCOPED_INDEX if scoped else DISEASE_INDEX
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    diseases = data.get("diseases", [])
    return diseases, path.name, data.get("stats", {}), scoped


# --------------------------------------------------------------------------
# audit
# --------------------------------------------------------------------------
def audit(
    aliases: AliasMap,
    diseases: Sequence[Dict[str, object]],
    scoped: bool = False,
) -> Dict[str, object]:
    species_diseases: Dict[str, Set[str]] = collections.defaultdict(set)
    species_links: Dict[str, int] = collections.Counter()
    resolution = collections.Counter()
    unmatched_names: Set[str] = set()
    ambiguous_names: Set[str] = set()
    matched_name_species: Dict[str, Set[str]] = collections.defaultdict(set)
    disease_hits = 0
    entries_total = 0

    for disease in diseases:
        disease_id = str(disease.get("disease_id") or "")
        for entry in disease.get("viruses", []) or []:
            raw = norm_space(str(entry.get("virus") or ""))
            if not raw:
                continue
            entries_total += 1
            species: Optional[str] = None
            how = ""
            if scoped:
                scoped_species = norm_space(str(entry.get("ictv_species") or ""))
                if scoped_species:
                    species, how = scoped_species, "scoped"
            if species is None:
                species, how = resolve_name(raw, aliases)
                if scoped:
                    how = "fallback_" + how
            resolution[how] += 1
            if species is None:
                if how.endswith("ambiguous"):
                    ambiguous_names.add(raw)
                else:
                    unmatched_names.add(raw)
                continue
            disease_hits += 1
            species_diseases[species].add(disease_id)
            species_links[species] += 1
            matched_name_species[raw].add(species)

    return {
        "species_diseases": dict(species_diseases),
        "species_links": dict(species_links),
        "resolution": dict(resolution),
        "unmatched_names": unmatched_names,
        "ambiguous_names": ambiguous_names,
        "matched_name_species": dict(matched_name_species),
        "disease_hits": disease_hits,
        "entries_total": entries_total,
    }


def build_missing_rows(
    universe: Set[str],
    with_disease: Set[str],
    lineage: Dict[str, Dict[str, str]],
    full_counts: Dict[str, int],
    matrix: Dict[str, Dict[str, object]],
) -> List[Dict[str, object]]:
    rows: List[Dict[str, object]] = []
    for species in universe - with_disease:
        info = lineage.get(species, {})
        cov = matrix.get(species)
        rows.append(
            {
                "species": species,
                "family": info.get("family", ""),
                "genus": info.get("genus", ""),
                "genome": info.get("genome", ""),
                "full_records": full_counts.get(species, 0),
                "has_primer": (cov or {}).get("has_primer"),
                "has_photo": (cov or {}).get("has_photo"),
            }
        )
    rows.sort(key=lambda r: (-int(r["full_records"]), str(r["species"]).lower()))
    return rows


def family_table(
    universe: Set[str],
    with_disease: Set[str],
    lineage: Dict[str, Dict[str, str]],
    full_counts: Dict[str, int],
) -> List[Dict[str, object]]:
    families: Dict[str, Set[str]] = collections.defaultdict(set)
    for species in universe:
        family = lineage.get(species, {}).get("family", "") or "Unclassified"
        families[family].add(species)

    table: List[Dict[str, object]] = []
    for family, members in families.items():
        hit = members & with_disease
        missing = sorted(
            members - hit,
            key=lambda s: (-full_counts.get(s, 0), s.lower()),
        )
        table.append(
            {
                "family": family,
                "species_total": len(members),
                "with_disease": len(hit),
                "coverage_pct": _pct(len(hit), len(members)),
                "top_missing_species": missing[:5],
            }
        )
    table.sort(key=lambda r: (-int(r["species_total"]), str(r["family"]).lower()))
    return table


def genus_table(
    universe: Set[str],
    with_disease: Set[str],
    lineage: Dict[str, Dict[str, str]],
    full_counts: Dict[str, int],
    limit: int = 30,
) -> List[Dict[str, object]]:
    genera: Dict[str, Set[str]] = collections.defaultdict(set)
    for species in universe:
        genus = lineage.get(species, {}).get("genus", "") or "Unclassified"
        genera[genus].add(species)

    rows: List[Dict[str, object]] = []
    for genus, members in genera.items():
        hit = members & with_disease
        missing = sorted(
            members - hit,
            key=lambda s: (-full_counts.get(s, 0), s.lower()),
        )
        rows.append(
            {
                "genus": genus,
                "species_total": len(members),
                "with_disease": len(hit),
                "coverage_pct": _pct(len(hit), len(members)),
                "top_missing_species": missing[:5],
            }
        )
    rows.sort(key=lambda r: (-int(r["species_total"]), -int(r["with_disease"]), str(r["genus"]).lower()))
    return rows[:limit]


def priority_rows(
    missing: Sequence[Dict[str, object]],
    matrix: Dict[str, Dict[str, object]],
    limit: int = 30,
) -> List[Dict[str, object]]:
    """Economic-importance proxy = primer + photo availability (no invention)."""
    scored: List[Dict[str, object]] = []
    for row in missing:
        records = int(row["full_records"])
        if records <= 0:
            continue
        species = str(row["species"])
        cov = matrix.get(species, {})
        primer = 1 if row.get("has_primer") else 0
        photo = 1 if row.get("has_photo") else 0
        symptom = 1 if cov.get("has_symptom") else 0
        score = records * (1.0 + 0.5 * primer + 0.5 * photo + 0.25 * symptom)
        scored.append(
            {
                "species": species,
                "family": row["family"],
                "genus": row["genus"],
                "full_records": records,
                "has_primer": row.get("has_primer"),
                "has_photo": row.get("has_photo"),
                "has_symptom": bool(symptom),
                "score": round(score, 1),
            }
        )
    scored.sort(key=lambda r: (-float(r["score"]), -int(r["full_records"]), str(r["species"]).lower()))
    return scored[:limit]


def stats_block(
    universe: Set[str],
    with_disease: Set[str],
    diseases_count: int,
    links: int,
    resolution: Dict[str, int],
    missing_total: int,
    truncated: bool,
    links_total: int = 0,
    links_mapped_all: Optional[int] = None,
) -> Dict[str, object]:
    return {
        "plant_species_total": len(universe),
        "species_with_disease": len(with_disease),
        "species_without_disease": len(universe - with_disease),
        "coverage_pct": _pct(len(with_disease), len(universe)),
        "diseases": diseases_count,
        "links": links,
        "links_total": links_total,
        "links_mapped_all": int(links if links_mapped_all is None else links_mapped_all),
        "missing_species_total": missing_total,
        "missing_species_truncated": truncated,
        "name_resolution": {str(k): int(v) for k, v in resolution.items()},
    }


# --------------------------------------------------------------------------
# markdown report
# --------------------------------------------------------------------------
def fmt_int(value: object) -> str:
    return f"{int(value):,}"


def yes_no(value: object) -> str:
    if value is None:
        return "?"
    return "yes" if value else "no"


def render_markdown(
    stats: Dict[str, object],
    scope: Dict[str, object],
    by_family: Sequence[Dict[str, object]],
    priority: Sequence[Dict[str, object]],
    disease_family_dist: Sequence[Tuple[str, int, float]],
    zero_families: Sequence[Dict[str, object]],
    unmatched_sample: Sequence[str],
    generated: str,
) -> str:
    lines: List[str] = []
    add = lines.append

    add("# 植物病毒病害层覆盖率审计（ICTV 物种口径）")
    add("")
    add(f"生成时间：{generated}　｜　脚本：`src/knowledge/disease_entities/build_disease_coverage.py`　｜　数据：`data/site/disease_coverage.json`")
    add("")
    add("## 1. 结论摘要")
    add("")
    add("| 指标 | 数值 |")
    add("|---|---:|")
    add(f"| 植物病毒物种全集（MSL41 + VMR Host source 含 plants） | **{fmt_int(stats['plant_species_total'])}** |")
    add(f"| 已有病害名的物种 | **{fmt_int(stats['species_with_disease'])}** |")
    add(f"| 尚无病害名的物种 | **{fmt_int(stats['species_without_disease'])}** |")
    add(f"| 物种覆盖率 | **{stats['coverage_pct']:.2f}%** |")
    add(f"| 病害实体数（disease_index） | {fmt_int(stats['diseases'])} |")
    add(f"| 已映射到本口径物种的病毒–病害链接 | {fmt_int(stats['links'])} |")
    add(f"| 链接总数（含未匹配/非植物） | {fmt_int(stats['links_total'])} |")
    add("")
    resolution = stats["name_resolution"]
    add(
        "名称解析（链接数）："
        + "，".join(f"{key} {fmt_int(value)}" for key, value in resolution.items())
        + "。"
    )
    add("")
    add("## 2. 口径（可复核）")
    add("")
    add(
        f"- 物种全集：MSL41 的 {fmt_int(scope['msl41_species_total'])} 个物种中，"
        f"VMR `Host source` 含 plants（含 `invertebrates, plants`、`plants (S)`）的 "
        f"{fmt_int(scope['vmr_plant_host_species'])} 个。"
    )
    add(
        f"- 补集检查：crosswalk `In_strict_baseline=1` 的 {fmt_int(scope['crosswalk_strict_baseline'])} 个物种全部落在上述集合内；"
        f"因本快照没有缺失 Host source 的物种，补集实际新增 0 个。"
    )
    add(
        f"- 敏感性口径（非本文分母）：把 `Plant_Virus_Full/Ref.Info` 使用过的物种标签并进来共 "
        f"{fmt_int(scope['db_label_universe'])} 个；其中多数是 NCBI 旧名/非 ICTV 物种，故不作主口径。"
        f"任务书提到的 5,181 / 5,342 量级最接近 Ref.Info（{fmt_int(scope['ref_info_species_labels'])}）与 "
        f"Full.Info（{fmt_int(scope['full_info_species_labels'])}）的标签数，与 ICTV 植物宿主集（{fmt_int(scope['primary_denominator'])}）不可混用。"
    )
    add(
        f"- 病害名来源：`data/site/{scope['disease_index_file']}`"
        f"（{fmt_int(stats['diseases'])} 病害 / {fmt_int(stats['links_total'])} 链接）；"
        + (
            "优先使用其中的 `ictv_species`/`virus_scope` 字段，仅有 ictv_species 为空时才回退到本地别名表。"
            if scope.get("disease_index_scoped")
            else "该文件无 scoped 版本，全部按本地权威别名表解析。"
        )
    )
    add("- 别名表只取权威列：MSL41 物种名、VMR `Virus name(s)`、crosswalk `NCBI_Names`、Ref.Info `Virus name(s)`；不做模糊匹配。")
    add("")
    add("## 3. 科级缺口 Top 20（按物种数降序）")
    add("")
    add("| 科 | 物种数 | 有病害名 | 覆盖率 | 缺口数 | 记录数最高的缺口物种（前 2） |")
    add("|---|---:|---:|---:|---:|---|")
    for row in by_family[:20]:
        missing = int(row["species_total"]) - int(row["with_disease"])
        top = "、".join(row["top_missing_species"][:2]) or "—"
        add(
            f"| {row['family']} | {row['species_total']} | {row['with_disease']} | "
            f"{row['coverage_pct']:.1f}% | {missing} | {top} |"
        )
    add("")
    add("## 4. 建议优先补的 30 个物种")
    add("")
    add(
        "判据：GenBank 记录数 × 无病害名 × 已有数据代理（primer/photo 存在性，symptom 作 0.25 权重）。"
        "`score = records × (1 + 0.5·primer + 0.5·photo + 0.25·symptom)`；不引入任何外部经济重要性判断。"
    )
    add("")
    add(
        "注意：列表中可能出现卫星（Betasatellite/Ageyesisatellite）或内源病毒（Alphaendornavirus），"
        "它们的病害名通常依附于辅助病毒或并不存在独立病害名，建议人工复核命名归属后再补录。"
    )
    add("")
    add("| # | 物种 | 科 | 记录数 | primer | photo | 得分 |")
    add("|---:|---|---|---:|:---:|:---:|---:|")
    for index, row in enumerate(priority, 1):
        add(
            f"| {index} | *{row['species']}* | {row['family']} | {fmt_int(row['full_records'])} | "
            f"{yes_no(row['has_primer'])} | {yes_no(row['has_photo'])} | {row['score']:.1f} |"
        )
    add("")
    if stats.get("missing_species_truncated"):
        add(
            f"`missing_species` 字段按记录数降序输出前 2,000 条；"
            f"另有 {fmt_int(int(stats['missing_species_total']) - 2000)} 个缺口物种未逐条列出（计数已计入 stats）。"
        )
        add("")
    add("## 5. 已有病害名物种的科分布与异常")
    add("")
    add("| 科 | 有病害名物种数 | 占全部已覆盖物种 |")
    add("|---|---:|---:|")
    for family, count, share in disease_family_dist[:12]:
        add(f"| {family} | {count} | {share:.1f}% |")
    add("")
    if zero_families:
        add(
            "**零覆盖科（物种数 ≥ 10）**："
            + "；".join(
                f"{r['family']}（{r['species_total']} 种，{','.join(r.get('genomes', [])) or 'n/a'}）"
                for r in zero_families
            )
            + "。"
        )
        add("")
        add(
            "这些 0% 科不是同一类问题：Tolecusatellitidae / Alphasatellitidae 是卫星实体，"
            "文献通常只给辅助病毒命名；Endornaviridae / Pseudoviridae 是内源或持久性复制元件；"
            "Fiersviridae 是噬菌体科（VMR 把部分物种标为 `plants (S)`）。"
            "因此这些科的 0% 主要反映命名习惯与类群性质，不能直接解读为“未研究的植物病原”。"
        )
        add("")
    add("## 6. 方法学与局限")
    add("")
    add(
        "1. **病害名语料有偏**：disease_index 以 DPV 摘要与本地文献句为主（10,773/10,830 条来自文献），"
        "覆盖偏向研究热点（Geminiviridae、Potyviridae），冷门科的低覆盖率部分是语料问题。"
    )
    add(
        f"2. **旧名/聚合名不强行归一**：仍有 {fmt_int(stats['links_total'] - stats['links_mapped_all'])} 条链接未能唯一映射"
        "（未命中权威别名表或别名歧义，如 `Banana streak virus`、`Citrus leprosis virus` 这类物种复合体/旧名）。"
        "按“不猜”原则不强行归属，因此物种覆盖率是**下界**。"
    )
    add(
        "3. **宿主口径会漏物种**：VMR `Host source` 为 `unknown (S)`/`invertebrates` 的物种即使实际侵染植物也不进分母；"
        "本快照 17,554 个 MSL41 物种中只有 2,782 个标注 plants，故 headline 覆盖率只代表“有植物宿主证据的 ICTV 物种”。"
        "反向噪声同样存在：Fiersviridae（43 种）是噬菌体科，却因 `plants (S)` 标注进入分母。"
    )
    add(
        f"4. **primer/photo 来自 coverage_matrix 的名称精确连接**："
        f"{fmt_int(scope['coverage_matrix_missing_species'])} 个物种不在该矩阵中，其 has_primer/has_photo 记为 null，"
        "优先分只用可用字段，不会把“未知”当作“没有”。"
    )
    add(
        "5. **数据库口径 vs ICTV 口径**：Full/Ref.Info 的物种标签合计 5,734 个，含大量 NCBI 旧名；"
        "若按数据库标签统计，覆盖率会因分母膨胀而进一步下降，两种口径不可直接比较。"
    )
    if unmatched_sample:
        add("")
        add("未匹配名称示例：" + "、".join(f"`{n}`" for n in unmatched_sample[:10]))
    add("")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--print-only", action="store_true", help="compute and print stats, write nothing")
    args = parser.parse_args(argv)

    msl = load_msl_species()
    host_sources, vmr_rows = load_vmr_host_sources()
    crosswalk = load_crosswalk()
    full_counts, full_family, full_rows, full_blank = stream_full_info()
    ref_species = load_ref_species()
    matrix = load_coverage_matrix()

    plant_host_species = {
        species
        for species, sources in host_sources.items()
        if any("plant" in source.lower() for source in sources)
    }
    strict = {name for name, info in crosswalk.items() if info["strict"]}

    # Supplement only where a species has no host-source row at all.  In this
    # snapshot that set is empty; the code stays so the rule is reproducible.
    no_host_row = set(msl) - set(host_sources)
    supplement = no_host_row & (strict | set(full_counts))
    universe = (plant_host_species & set(msl)) | supplement

    db_label_universe = plant_host_species | set(full_counts) | ref_species

    aliases = build_alias_map(msl, crosswalk)
    diseases, disease_source, disease_stats, scoped = load_diseases()
    result = audit(aliases, diseases, scoped=scoped)

    species_diseases = result["species_diseases"]
    with_disease_all = set(species_diseases)
    with_disease = with_disease_all & universe
    links_universe = sum(int(result["species_links"].get(species, 0)) for species in universe)

    lineage: Dict[str, Dict[str, str]] = {}
    for species in universe:
        row = dict(msl.get(species, {}))
        cw = crosswalk.get(species, {})
        if not row.get("family"):
            row["family"] = str(cw.get("family", ""))
        if not row.get("genus"):
            row["genus"] = str(cw.get("genus", ""))
        if not row.get("genome"):
            row["genome"] = str(cw.get("genome", ""))
        lineage[species] = row

    missing_all = build_missing_rows(universe, with_disease, lineage, full_counts, matrix)
    truncated = len(missing_all) > 2000
    missing_out = missing_all[:2000]

    by_family = family_table(universe, with_disease, lineage, full_counts)
    by_genus = genus_table(universe, with_disease, lineage, full_counts)

    # Sensitivity: same matcher over the wider database-label universe.
    sens_universe = set(db_label_universe)
    sens_result = audit(aliases, diseases, scoped=scoped)
    sens_with = set(sens_result["species_diseases"]) & sens_universe
    sens_links = sum(int(sens_result["species_links"].get(species, 0)) for species in sens_universe)
    sens_stats = stats_block(
        sens_universe,
        sens_with,
        len(diseases),
        sens_links,
        sens_result["resolution"],
        len(sens_universe - sens_with),
        False,
        int(sens_result["entries_total"]),
        int(sens_result["disease_hits"]),
    )

    stats = stats_block(
        universe,
        with_disease,
        len(diseases),
        links_universe,
        result["resolution"],
        len(missing_all),
        truncated,
        int(result["entries_total"]),
        int(result["disease_hits"]),
    )

    scope = {
        "primary": "MSL41 ICTV species with VMR Host source containing 'plants'",
        "msl41_species_total": len(msl),
        "vmr_species_total": len(host_sources),
        "vmr_rows": vmr_rows,
        "vmr_plant_host_species": len(plant_host_species),
        "crosswalk_species": len(crosswalk),
        "crosswalk_strict_baseline": len(strict),
        "full_info_species_labels": len(full_counts),
        "full_info_records": full_rows,
        "full_info_blank_species_rows": full_blank,
        "ref_info_species_labels": len(ref_species),
        "db_label_universe": len(db_label_universe),
        "coverage_matrix_species": len(matrix),
        "coverage_matrix_missing_species": len(universe - set(matrix)),
        "primary_denominator": len(universe),
        "species_without_host_source_row": len(no_host_row),
        "supplement_added": len(supplement),
        "alias_keys": len(aliases),
        "alias_ambiguous_keys": len(aliases.ambiguous_keys),
        "alias_sources": dict(aliases.source_counts),
        "disease_index_file": disease_source,
        "disease_index_stats": disease_stats,
        "disease_index_scoped": scoped,
        "sensitivity_stats_db_label_universe": sens_stats,
    }

    # Cross-check: streamed Full.Info counts vs crosswalk's cached Full_records.
    mismatches = 0
    checked = 0
    for species, info in crosswalk.items():
        cached = int(info["full_records"])
        live = int(full_counts.get(species, 0))
        checked += 1
        if cached != live:
            mismatches += 1

    stats["diagnostics"] = {
        "full_info_rows_streamed": full_rows,
        "full_info_row_sum_check": sum(full_counts.values()),
        "crosswalk_full_records_checked": checked,
        "crosswalk_full_records_mismatches": mismatches,
        "species_resolved_outside_universe": len(with_disease_all - universe),
    }

    # Family distribution of species that do have a disease name.
    covered_family: Dict[str, int] = collections.Counter(
        lineage.get(species, {}).get("family", "") or "Unclassified"
        for species in with_disease
    )
    total_covered = max(1, len(with_disease))
    disease_family_dist = [
        (family, count, 100.0 * count / total_covered)
        for family, count in covered_family.most_common()
    ]
    zero_families = [
        dict(row)
        for row in by_family
        if int(row["with_disease"]) == 0 and int(row["species_total"]) >= 10
    ]
    family_genomes: Dict[str, Set[str]] = collections.defaultdict(set)
    for species in universe:
        family_genomes[lineage.get(species, {}).get("family", "")].add(
            lineage.get(species, {}).get("genome", "")
        )
    for row in zero_families:
        row["genomes"] = sorted(g for g in family_genomes.get(str(row["family"]), set()) if g)

    generated = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    payload = {
        "generated": generated,
        "scope_definition": scope,
        "stats": stats,
        "by_family": by_family,
        "by_genus_top30": by_genus,
        "missing_species": missing_out,
    }

    if not args.print_only:
        atomic_write_text(OUT_JSON, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")

    priority = priority_rows(missing_out, matrix)
    if not args.print_only:
        markdown = render_markdown(
            stats,
            scope,
            by_family,
            priority,
            disease_family_dist,
            zero_families,
            sorted(result["unmatched_names"], key=str.lower),
            generated,
        )
        atomic_write_text(OUT_MD, markdown + "\n")

    # ------------------------------------------------------------------
    # console report
    # ------------------------------------------------------------------
    print("=" * 74)
    print("DISEASE-LAYER COVERAGE AUDIT")
    print("=" * 74)
    print(f"generated                 : {generated}")
    print(f"disease index             : {disease_source}")
    print(f"MSL41 species             : {len(msl):,}")
    print(f"VMR rows                  : {vmr_rows:,}")
    print(f"VMR plant-host species    : {len(plant_host_species):,}")
    print(f"crosswalk strict baseline : {len(strict):,}")
    print(f"Full.Info species labels  : {len(full_counts):,} ({full_rows:,} rows)")
    print(f"Ref.Info species labels   : {len(ref_species):,}")
    print(f"DB label universe (sens.) : {len(db_label_universe):,}")
    print(f"PRIMARY DENOMINATOR       : {len(universe):,}")
    print(f"supplement added          : {len(supplement):,} (species without host-source row: {len(no_host_row)})")
    print("-" * 74)
    print(f"plant_species_total       : {stats['plant_species_total']:,}")
    print(f"species_with_disease      : {stats['species_with_disease']:,}")
    print(f"species_without_disease   : {stats['species_without_disease']:,}")
    print(f"coverage_pct              : {stats['coverage_pct']:.2f}%")
    print(f"diseases                  : {stats['diseases']:,}")
    print(f"links                     : {stats['links']:,}")
    print(f"name resolution           : {stats['name_resolution']}")
    print(f"alias keys / ambiguous    : {len(aliases):,} / {len(aliases.ambiguous_keys):,}")
    print(f"missing rows (total/out)  : {len(missing_all):,} / {len(missing_out):,}  truncated={truncated}")
    print(f"full_records sum check    : {sum(full_counts.values()):,} (rows {full_rows:,})")
    print(f"crosswalk records mismatches: {mismatches:,} / {checked:,} checked")
    print("-" * 74)
    print("largest 5 families:")
    for row in by_family[:5]:
        print(
            f"  {row['family']:<28} total={row['species_total']:>4} "
            f"with={row['with_disease']:>4} cov={row['coverage_pct']:>6.2f}%"
        )
    ranked = [r for r in by_family if int(r["species_total"]) >= 10]
    broad = sorted(ranked, key=lambda r: (-float(r["coverage_pct"]), -int(r["species_total"])))
    print("top 5 families by coverage (species_total >= 10):")
    for row in broad[:5]:
        print(
            f"  {row['family']:<28} total={row['species_total']:>4} "
            f"with={row['with_disease']:>4} cov={row['coverage_pct']:>6.2f}%"
        )
    print("bottom 5 families by coverage (species_total >= 10):")
    for row in list(reversed(broad))[:5]:
        print(
            f"  {row['family']:<28} total={row['species_total']:>4} "
            f"with={row['with_disease']:>4} cov={row['coverage_pct']:>6.2f}%"
        )
    print("-" * 74)
    print(f"sensitivity (DB label universe) coverage: {sens_stats['coverage_pct']:.2f}% "
          f"({sens_stats['species_with_disease']:,}/{sens_stats['plant_species_total']:,})")
    print("top 10 priority species:")
    for index, row in enumerate(priority[:10], 1):
        print(
            f"  {index:>2}. {row['species']} [{row['family']}] "
            f"records={row['full_records']:,} primer={row['has_primer']} "
            f"photo={row['has_photo']} score={row['score']}"
        )
    if not args.print_only:
        print("-" * 74)
        print(f"wrote {OUT_JSON}")
        print(f"wrote {OUT_MD}")
    print("=" * 74)
    return 0


if __name__ == "__main__":
    sys.exit(main())
