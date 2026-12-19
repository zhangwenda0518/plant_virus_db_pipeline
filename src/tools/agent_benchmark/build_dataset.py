#!/usr/bin/env python3
"""Build a deterministic, domain-specific benchmark for PlantVirusDB.

The benchmark is generated from the repository's own reference tables -- not
from hand-written fiction.  Six task families are produced:

  taxonomy           family / genus of a named virus          (Ref.Info)
  host_vector        recorded host plants + insect vectors     (virus_vector_host.tsv)
  structures         PDB + AlphaFoldDB + RVPSD record count   (structures_index.tsv)
  onekp_association  known / extended / novel OneKP call       (virus_host_full_analysis.csv)
  multi_hop          family + vector + structure join          (three tables)
  unanswerable       plausible but absent virus names          (negative control)

Each JSONL record carries the question, gold answer, acceptable alternatives,
required entities, source files, a small formalisation object, and an
``unanswerable`` flag.  The output is deterministic for a fixed seed.

Usage
-----
    python src/tools/agent_benchmark/build_dataset.py
    python src/tools/agent_benchmark/build_dataset.py --out-dir src/tools/agent_benchmark --seed 42
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

SEED = 42
ROOT = Path(__file__).resolve().parents[1].parent.parent

REF_INFO = ROOT / "data" / "site" / "Plant_Virus_Ref.Info.tsv"
VECTOR_HOST = ROOT / "src/tools/plant_insect" / "virus_vector_host.tsv"
STRUCTURES = ROOT / "src/tools/uniprot_structures" / "structures_index.tsv"
ONEKP = ROOT / "src/tools/onekp_virus" / "virus_host_full_analysis.csv"
DPV_DIR = ROOT / "src/knowledge/rag" / "databases" / "dpv_md"
NUMBERS = ROOT / "data" / "site" / "NUMBERS.md"
PRIMER_SUMMARY = ROOT / "data" / "site" / "primers" / "primer_summary.tsv"
PRIMER_DB = ROOT / "src/tools/virus_primer" / "primer_database.db"

TASK_TYPES = [
    "taxonomy",
    "host_vector",
    "structures",
    "onekp_association",
    "multi_hop",
    "unanswerable",
]

# Preferred counts.  The builder degrades to fewer records if a source is
# missing or a candidate pool is smaller than expected.
N_TAXONOMY_FAMILY = 20
N_TAXONOMY_GENUS = 20
N_HOST_VECTOR = 30
N_STRUCTURES = 20
N_ONEKP = 25
N_MULTIHOP = 20
N_UNANSWERABLE = 20

ONEKP_QUOTAS = {
    "Novel association": 12,
    "Known (host match)": 8,
    "Extended (same genus)": 3,
    "Extended (same family)": 2,
}

ONEKP_ACCEPT = {
    "Novel association": ["novel association", "novel"],
    "Known (host match)": ["known host match", "known host", "known association", "known"],
    "Extended (same genus)": ["extended same genus", "same genus", "extended"],
    "Extended (same family)": ["extended same family", "same family", "extended"],
}

REFUSAL_ANSWER = "No evidence in the database; this virus is not recorded."

FAKE_EPITHETS = [
    "ficticius",
    "nullius",
    "commenticius",
    "subdolus",
    "imaginarius",
    "phantasticus",
    "fallacius",
    "nusquamensis",
    "absentivirus",
    "vacuus",
    "perplexus",
    "inenarrabilis",
]

WARNINGS: List[str] = []


# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------

def norm_name(value: Any) -> str:
    """ASCII-fold, lowercase, strip parentheticals, collapse punctuation."""
    s = unicodedata.normalize("NFKD", str(value or ""))
    s = s.encode("ascii", "ignore").decode("ascii")
    s = s.lower()
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def is_clean_name(name: str) -> bool:
    """Reject strain fragments, bracketed synonyms, and other noisy labels."""
    if not name:
        return False
    name = str(name).strip()
    if not (4 <= len(name) <= 90):
        return False
    low = name.lower()
    bad_markers = (
        "[", "]", " sp.", "unidentified", "uncultured", "isolate", "strain",
        "aff.", "cf.", "/", "?", "(", ")",
    )
    if any(marker in low for marker in bad_markers):
        return False
    if low.endswith("satellite") or low.endswith("satellite rna"):
        return False
    if not re.search(r"[A-Za-z]", name):
        return False
    return True


def is_common_name(name: str) -> bool:
    """Heuristic: common names have >=3 tokens and do not start with *virus*."""
    tokens = str(name or "").split()
    if len(tokens) < 3:
        return False
    if tokens[0].lower().endswith("virus"):
        return False
    return True


def is_clean_vector(value: str) -> bool:
    """Reject family-level vector labels such as ``Aphididae``.

    The vector table mixes species, genera, and family labels.  A question that
    asks for a vector is only meaningful when the recorded value names an
    organism rather than a whole family, so family labels ending in ``-idae``
    are dropped.  Genus-only labels (e.g. ``Thrips``) are kept.
    """
    value = str(value or "").strip()
    if not is_clean_name(value):
        return False
    if value.lower().endswith("idae"):
        return False
    return True


def pick_display(counter: Counter) -> str:
    """Most frequent spelling; ties broken by length then alphabetically."""
    if not counter:
        return ""
    return sorted(counter.items(), key=lambda kv: (-kv[1], len(kv[0]), kv[0]))[0][0]


def strip_parentheticals(value: str) -> str:
    """Remove nested parentheticals, e.g. organism labels with strain names."""
    s = str(value or "").strip()
    previous = None
    while previous != s:
        previous = s
        s = re.sub(r"\s*\([^)]*\)", "", s)
    s = s.replace("(", " ").replace(")", " ")
    return re.sub(r"\s+", " ", s).strip()


def sample_items(
    items: Sequence[Any],
    k: int,
    rng: random.Random,
    key=None,
) -> List[Any]:
    """Deterministic sample; sorting makes the output stable across runs."""
    items = list(items)
    if k <= 0 or not items:
        return []
    picked = items if len(items) <= k else rng.sample(items, k)
    if key is not None:
        picked = sorted(picked, key=key)
    return picked


def dedupe_sorted(values: Iterable[str]) -> List[str]:
    """Case/punctuation-insensitive dedupe, display spelling preserved."""
    seen = {}
    for value in values:
        value = str(value or "").strip()
        if not value:
            continue
        key = norm_name(value)
        if key and key not in seen:
            seen[key] = value
    return sorted(seen.values(), key=lambda v: (v.lower(), v))


def drop_redundant_taxa(values: Iterable[str]) -> List[str]:
    """Drop genus-level values when a species of that genus is also present.

    ``Vitis`` + ``Vitis vinifera`` is a single host record, not two.  Keeping
    both would inflate the gold list and make containment scoring too easy.
    """
    values = dedupe_sorted(values)
    normalized = [(value, norm_name(value)) for value in values]
    kept: List[str] = []
    for value, key in normalized:
        if not key:
            continue
        redundant = any(
            other_key != key and other_key.startswith(key + " ")
            for _other, other_key in normalized
        )
        if not redundant:
            kept.append(value)
    return kept


# ---------------------------------------------------------------------------
# Source loading
# ---------------------------------------------------------------------------

def read_tsv(path: Path) -> List[Dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def read_csv(path: Path) -> List[Dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def load_dpv_names(path: Path = DPV_DIR) -> set:
    """Names of DPV markdown documents, used only as a subject-pool preference."""
    if not path.is_dir():
        return set()
    return {
        norm_name(child.stem.replace("_", " "))
        for child in path.glob("*.md")
        if child.is_file()
    }


def load_ref(path: Path) -> Tuple[Dict[str, Dict[str, Any]], int]:
    """Return normalized name -> display/family/genus plus raw record count."""
    names: Dict[str, Dict[str, Any]] = {}
    raw_records = 0
    if not path.is_file():
        WARNINGS.append("missing reference table: %s" % path)
        return names, 0
    for row in read_tsv(path):
        raw_records += 1
        family = (row.get("VMR_Family") or "").strip()
        genus = (row.get("VMR_Genus") or "").strip()
        for column in ("Species_NCBI", "Species_Canonical", "Species_ICTV"):
            name = (row.get(column) or "").strip()
            if not is_clean_name(name):
                continue
            key = norm_name(name)
            if not key:
                continue
            entry = names.setdefault(
                key,
                {
                    "display": Counter(),
                    "family": Counter(),
                    "genus": Counter(),
                },
            )
            entry["display"][name] += 1
            if family:
                entry["family"][family] += 1
            if genus:
                entry["genus"][genus] += 1
    finalized: Dict[str, Dict[str, Any]] = {}
    for key, entry in names.items():
        families = [value for value, _count in entry["family"].most_common()]
        genera = [value for value, _count in entry["genus"].most_common()]
        finalized[key] = {
            "display": pick_display(entry["display"]),
            "family": families[0] if len(families) == 1 else None,
            "genus": genera[0] if len(genera) == 1 else None,
            "n_observations": sum(entry["display"].values()),
        }
    return finalized, raw_records


def load_vector_host(path: Path) -> Tuple[Dict[str, Dict[str, Any]], int]:
    """Return normalized virus -> display, hosts, vectors, families."""
    viruses: Dict[str, Dict[str, Any]] = {}
    raw_records = 0
    if not path.is_file():
        WARNINGS.append("missing vector-host table: %s" % path)
        return viruses, 0
    for row in read_tsv(path):
        raw_records += 1
        virus = (row.get("Virus Name") or "").strip()
        if not is_clean_name(virus):
            continue
        key = norm_name(virus)
        entry = viruses.setdefault(
            key,
            {
                "display": Counter(),
                "hosts": set(),
                "vectors": set(),
                "families": Counter(),
            },
        )
        entry["display"][virus] += 1
        host = (row.get("Virus Host") or "").strip()
        vector = (row.get("Vector") or "").strip()
        if host:
            entry["hosts"].add(host)
        if vector:
            entry["vectors"].add(vector)
        family = (row.get("Virus Family") or "").strip()
        if family:
            entry["families"][family] += 1
    return viruses, raw_records


def load_structures(path: Path) -> Tuple[Dict[str, Dict[str, Any]], int]:
    """Aggregate structure records by virus base name.

    ``pdb`` is a set of PDB IDs; ``afdb`` and ``rvpsd`` are sets of model
    filenames.  The benchmark's ``total`` is PDB + AFDB + RVPSD.  BFVD and
    self-fold columns are deliberately excluded because the task asks for the
    three sources named in the question.
    """
    organisms: Dict[str, Dict[str, Any]] = {}
    raw_records = 0
    if not path.is_file():
        WARNINGS.append("missing structure index: %s" % path)
        return organisms, 0
    for row in read_tsv(path):
        raw_records += 1
        base = strip_parentheticals((row.get("organism") or "").strip())
        if not is_clean_name(base):
            continue
        key = norm_name(base)
        if not key:
            continue
        entry = organisms.setdefault(
            key,
            {
                "display": Counter(),
                "pdb": set(),
                "afdb": set(),
                "rvpsd": set(),
            },
        )
        entry["display"][base] += 1
        pdb = (row.get("pdb_ids") or "").strip()
        if pdb:
            for token in re.split(r"[;,\s]+", pdb):
                token = token.strip().upper()
                if token:
                    entry["pdb"].add(token)
        afdb = (row.get("afdb_model") or "").strip()
        if afdb:
            entry["afdb"].add(afdb)
        rvpsd = (row.get("rvpsd_model") or "").strip()
        if rvpsd:
            entry["rvpsd"].add(rvpsd)
    return organisms, raw_records


def load_onekp(path: Path) -> Tuple[List[Dict[str, str]], int]:
    if not path.is_file():
        WARNINGS.append("missing OneKP analysis: %s" % path)
        return [], 0
    rows = read_csv(path)
    return rows, len(rows)


def load_numbers(path: Path = NUMBERS) -> Dict[str, str]:
    """Parse the generated headline numbers table, if present."""
    if not path.is_file():
        return {}
    out: Dict[str, str] = {}
    pattern = re.compile(r"\|\s*`([^`]+)`\s*\|\s*([^|]+?)\s*\|")
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        match = pattern.search(line)
        if match:
            out[match.group(1).strip()] = match.group(2).strip()
    return out


def load_primer_summary(path: Path = PRIMER_SUMMARY) -> Dict[str, str]:
    if not path.is_file():
        return {}
    out: Dict[str, str] = {}
    for row in read_tsv(path):
        metric = (row.get("Metric") or "").strip()
        value = (row.get("Value") or "").strip()
        if metric:
            out[metric] = value
    return out


# ---------------------------------------------------------------------------
# Task builders
# ---------------------------------------------------------------------------

def build_taxonomy(
    ref: Dict[str, Dict[str, Any]],
    dpv: set,
    rng: random.Random,
    n_family: int = N_TAXONOMY_FAMILY,
    n_genus: int = N_TAXONOMY_GENUS,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    pool = [
        (key, value)
        for key, value in ref.items()
        if value.get("family")
    ]
    pool.sort(key=lambda item: (item[1]["display"].lower(), item[0]))

    def prefers_dpv(item: Tuple[str, Dict[str, Any]]) -> bool:
        return norm_name(item[1]["display"]) in dpv

    family_candidates = [item for item in pool if item[1].get("family")]
    family_dpv = [item for item in family_candidates if prefers_dpv(item)]
    family_pool = family_dpv if len(family_dpv) >= n_family else family_candidates
    family_sample = sample_items(
        family_pool, n_family, rng, key=lambda item: item[1]["display"].lower()
    )
    used = {key for key, _value in family_sample}

    genus_candidates = [
        item for item in pool
        if item[1].get("genus") and item[0] not in used
    ]
    genus_dpv = [item for item in genus_candidates if prefers_dpv(item)]
    genus_pool = genus_dpv if len(genus_dpv) >= n_genus else genus_candidates
    genus_sample = sample_items(
        genus_pool, n_genus, rng, key=lambda item: item[1]["display"].lower()
    )
    if len(genus_sample) < n_genus:
        extra_pool = [item for item in genus_candidates if item not in genus_sample]
        genus_sample += sample_items(
            extra_pool, n_genus - len(genus_sample), rng,
            key=lambda item: item[1]["display"].lower(),
        )

    records: List[Dict[str, Any]] = []
    for property_name, subset in (("family", family_sample), ("genus", genus_sample)):
        for _key, value in subset:
            subject = value["display"]
            gold = value[property_name]
            if not gold:
                continue
            records.append(
                {
                    "id": "",
                    "task_type": "taxonomy",
                    "difficulty": "easy" if property_name == "family" else "medium",
                    "question": "Which %s does %s belong to?" % (property_name, subject),
                    "gold_answer": gold,
                    "acceptable_answers": [gold],
                    "required_entities": [subject, gold],
                    "source_files": ["data/site/Plant_Virus_Ref.Info.tsv"],
                    "formalization": {
                        "subject": subject,
                        "relation": "%s_of" % property_name,
                        "object": gold,
                        "subject_pool": (
                            "dpv_corpus_preferred"
                            if norm_name(subject) in dpv
                            else "reference_taxonomy"
                        ),
                    },
                    "unanswerable": False,
                }
            )
    meta = {
        "reference_entities": len(ref),
        "taxonomy_pool": len(family_candidates),
        "taxonomy_dpv_pool": len(family_dpv),
        "family_questions": len([r for r in records if "family" in r["question"]]),
        "genus_questions": len([r for r in records if "genus" in r["question"]]),
    }
    return records, meta


def build_host_vector(
    vector_host: Dict[str, Dict[str, Any]],
    dpv: set,
    rng: random.Random,
    n: int = N_HOST_VECTOR,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    candidates: List[Dict[str, Any]] = []
    for _key, entry in vector_host.items():
        if not entry["hosts"] or not entry["vectors"]:
            continue
        # Host/vector gold is the table's recorded set.  Redundant-looking
        # pairs such as "Vitis" + "Vitis vinifera" are both genuine rows, so
        # they are kept; only empty/noisy labels are removed.
        hosts = dedupe_sorted(
            value for value in entry["hosts"] if is_clean_name(value)
        )
        vectors = dedupe_sorted(
            value for value in entry["vectors"] if is_clean_name(value)
        )
        if not hosts or not vectors:
            continue
        total = len(hosts) + len(vectors)
        if total < 2 or total > 6:
            continue
        display = pick_display(entry["display"])
        if not is_clean_name(display):
            continue
        candidates.append(
            {
                "display": display,
                "hosts": hosts,
                "vectors": vectors,
                "total": total,
                "in_dpv": norm_name(display) in dpv,
            }
        )
    candidates.sort(key=lambda item: item["display"].lower())
    dpv_candidates = [
        item for item in candidates
        if item["in_dpv"] and item["total"] >= 3
    ]
    pool = dpv_candidates if len(dpv_candidates) >= n else candidates
    selected = sample_items(pool, n, rng, key=lambda item: item["display"].lower())

    records: List[Dict[str, Any]] = []
    for item in selected:
        hosts, vectors = item["hosts"], item["vectors"]
        subject = item["display"]
        gold = "Hosts: %s. Vectors: %s." % ("; ".join(hosts), "; ".join(vectors))
        records.append(
            {
                "id": "",
                "task_type": "host_vector",
                "difficulty": (
                    "easy" if item["total"] <= 2
                    else "medium" if item["total"] <= 4
                    else "hard"
                ),
                "question": (
                    "Which host plants and vectors are recorded for %s "
                    "in the platform's virus-vector-host table?" % subject
                ),
                "gold_answer": gold,
                "acceptable_answers": hosts + vectors + [gold],
                "required_entities": [subject] + hosts + vectors,
                "source_files": ["src/tools/plant_insect/virus_vector_host.tsv"],
                "formalization": {
                    "subject": subject,
                    "relation": "host_vector_of",
                    "hosts": hosts,
                    "vectors": vectors,
                    "answer_entities": hosts + vectors,
                    "n_hosts": len(hosts),
                    "n_vectors": len(vectors),
                },
                "unanswerable": False,
            }
        )
    meta = {
        "vector_host_viruses": len(vector_host),
        "host_vector_pool": len(candidates),
        "host_vector_dpv_pool": len(dpv_candidates),
    }
    return records, meta


def build_structures(
    structures: Dict[str, Dict[str, Any]],
    ref: Dict[str, Dict[str, Any]],
    dpv: set,
    rng: random.Random,
    n: int = N_STRUCTURES,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    candidates: List[Dict[str, Any]] = []
    for key, entry in structures.items():
        if key not in ref:
            continue  # only viruses that also exist in the reference taxonomy
        display = pick_display(entry["display"])
        if not is_clean_name(display):
            continue
        pdb = len(entry["pdb"])
        afdb = len(entry["afdb"])
        rvpsd = len(entry["rvpsd"])
        total = pdb + afdb + rvpsd
        if total < 1 or total > 40:
            continue
        candidates.append(
            {
                "display": display,
                "pdb": pdb,
                "afdb": afdb,
                "rvpsd": rvpsd,
                "total": total,
                "nonzero_sources": sum(1 for value in (pdb, afdb, rvpsd) if value),
                "has_pdb": pdb > 0,
                "in_dpv": norm_name(display) in dpv,
            }
        )
    candidates.sort(key=lambda item: item["display"].lower())

    # Prefer questions whose answer genuinely combines several sources: a
    # virus with PDB + AFDB + RVPSD records is more informative than one with
    # a single AFDB model, and it is more likely to expose a tool mismatch.
    tiers = [
        [
            item for item in candidates
            if item["in_dpv"] and item["nonzero_sources"] >= 2 and item["has_pdb"]
        ],
        [
            item for item in candidates
            if item["in_dpv"] and item["nonzero_sources"] >= 2
        ],
        [item for item in candidates if item["nonzero_sources"] >= 2],
        candidates,
    ]
    pool = next((tier for tier in tiers if len(tier) >= n), candidates)
    selected = sample_items(pool, n, rng, key=lambda item: item["display"].lower())

    records: List[Dict[str, Any]] = []
    for item in selected:
        subject = item["display"]
        pdb, afdb, rvpsd = item["pdb"], item["afdb"], item["rvpsd"]
        total = item["total"]
        gold = "Total: %d (PDB %d, AFDB %d, RVPSD %d)." % (total, pdb, afdb, rvpsd)
        records.append(
            {
                "id": "",
                "task_type": "structures",
                "difficulty": (
                    "easy" if total <= 3
                    else "medium" if total <= 10
                    else "hard"
                ),
                "question": (
                    "According to the platform's structure index, how many PDB, "
                    "AlphaFoldDB, and RVPSD structures are available for %s in total?"
                    % subject
                ),
                "gold_answer": gold,
                "acceptable_answers": [
                    str(total),
                    "%d structures" % total,
                    "%d structure records" % total,
                    "PDB %d, AFDB %d, RVPSD %d" % (pdb, afdb, rvpsd),
                    "%d PDB + %d AFDB + %d RVPSD" % (pdb, afdb, rvpsd),
                ],
                "required_entities": [subject],
                "source_files": [
                    "src/tools/uniprot_structures/structures_index.tsv"
                ],
                "formalization": {
                    "subject": subject,
                    "relation": "structure_count",
                    "counts": {
                        "PDB": pdb,
                        "AFDB": afdb,
                        "RVPSD": rvpsd,
                        "total": total,
                    },
                },
                "unanswerable": False,
            }
        )
    meta = {
        "structure_organisms": len(structures),
        "structure_candidates": len(candidates),
        "structure_dpv_candidates": sum(1 for item in candidates if item["in_dpv"]),
        "structure_multisource_candidates": sum(
            1 for item in candidates if item["nonzero_sources"] >= 2
        ),
    }
    return records, meta


def scaled_onekp_quotas(n: int) -> Dict[str, int]:
    """Scale the default category mix to an arbitrary total."""
    base_total = sum(ONEKP_QUOTAS.values())
    quotas = {
        category: int(round(value * n / base_total))
        for category, value in ONEKP_QUOTAS.items()
    }
    difference = n - sum(quotas.values())
    order = sorted(quotas, key=lambda category: (-quotas[category], category))
    index = 0
    while difference and order:
        category = order[index % len(order)]
        if difference > 0:
            quotas[category] += 1
            difference -= 1
        elif quotas[category] > 0:
            quotas[category] -= 1
            difference += 1
        index += 1
    return quotas


def build_onekp(
    rows: List[Dict[str, str]],
    dpv: set,
    rng: random.Random,
    n: int = N_ONEKP,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    grouped: Dict[Tuple[str, str], Dict[str, Any]] = {}
    category_counts: Counter = Counter()
    for row in rows:
        virus = (row.get("virus") or "").strip()
        host = (row.get("host_species") or "").strip()
        category = (row.get("category") or "").strip()
        if category not in ONEKP_QUOTAS:
            continue
        if not is_clean_name(virus) or not is_clean_name(host):
            continue
        key = (norm_name(virus), norm_name(host))
        entry = grouped.setdefault(
            key,
            {"virus": Counter(), "host": Counter(), "categories": Counter()},
        )
        entry["virus"][virus] += 1
        entry["host"][host] += 1
        entry["categories"][category] += 1
        category_counts[category] += 1

    items: List[Dict[str, Any]] = []
    for _key, entry in grouped.items():
        categories = list(entry["categories"])
        if len(categories) != 1:
            continue  # ambiguous duplicate rows are excluded
        items.append(
            {
                "virus": pick_display(entry["virus"]),
                "host": pick_display(entry["host"]),
                "category": categories[0],
                "in_dpv": norm_name(pick_display(entry["virus"])) in dpv,
            }
        )

    selected: List[Dict[str, Any]] = []
    selected_keys = set()
    for category, quota in scaled_onekp_quotas(n).items():
        pool = [
            item for item in items
            if item["category"] == category
            and (norm_name(item["virus"]), norm_name(item["host"])) not in selected_keys
        ]
        take = sample_items(
            pool, quota, rng,
            key=lambda item: (item["virus"].lower(), item["host"].lower()),
        )
        selected.extend(take)
        selected_keys.update(
            (norm_name(item["virus"]), norm_name(item["host"])) for item in take
        )

    if len(selected) < n:
        remaining = [
            item for item in items
            if (norm_name(item["virus"]), norm_name(item["host"])) not in selected_keys
        ]
        selected.extend(
            sample_items(
                remaining, n - len(selected), rng,
                key=lambda item: (item["virus"].lower(), item["host"].lower()),
            )
        )
    selected = selected[:n]
    selected.sort(key=lambda item: (item["virus"].lower(), item["host"].lower()))

    records: List[Dict[str, Any]] = []
    for item in selected:
        virus, host, category = item["virus"], item["host"], item["category"]
        records.append(
            {
                "id": "",
                "task_type": "onekp_association",
                "difficulty": (
                    "easy" if category in ("Novel association", "Known (host match)")
                    else "medium"
                ),
                "question": (
                    "In the OneKP virus-host association analysis, how is the "
                    "association between %s and %s classified (known, extended, "
                    "or novel)?" % (virus, host)
                ),
                "gold_answer": category,
                "acceptable_answers": ONEKP_ACCEPT[category],
                "required_entities": [virus, host],
                "source_files": [
                    "src/tools/onekp_virus/virus_host_full_analysis.csv"
                ],
                "formalization": {
                    "subject": virus,
                    "relation": "onekp_association_with",
                    "object": host,
                    "category": category,
                },
                "unanswerable": False,
            }
        )
    meta = {
        "onekp_records": len(rows),
        "onekp_pairs": len(grouped),
        "onekp_category_counts": dict(category_counts),
    }
    return records, meta


def build_multihop(
    vector_host: Dict[str, Dict[str, Any]],
    ref: Dict[str, Dict[str, Any]],
    structures: Dict[str, Dict[str, Any]],
    dpv: set,
    rng: random.Random,
    n: int = N_MULTIHOP,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    # Presence (>=1 structure record) is enough for the multi-hop predicate.
    structure_present = {
        key for key, entry in structures.items()
        if len(entry["pdb"]) + len(entry["afdb"]) + len(entry["rvpsd"]) >= 1
    }
    pairs: Dict[Tuple[str, str], set] = defaultdict(set)
    for key, entry in vector_host.items():
        reference = ref.get(key)
        if not reference or not reference.get("family"):
            continue
        if key not in structure_present:
            continue
        display = pick_display(entry["display"])
        if not is_clean_name(display):
            continue
        vectors = drop_redundant_taxa(
            value for value in entry["vectors"] if is_clean_vector(value)
        )
        for vector in vectors:
            pairs[(reference["family"], vector)].add(display)

    candidates: List[Dict[str, Any]] = []
    for (family, vector), viruses in pairs.items():
        viruses = dedupe_sorted(viruses)
        if not (1 <= len(viruses) <= 6):
            continue
        viruses.sort(key=lambda name: (norm_name(name) not in dpv, name.lower()))
        candidates.append(
            {
                "family": family,
                "vector": vector,
                "viruses": viruses,
                "unique": len(viruses) == 1,
                "in_dpv": any(norm_name(name) in dpv for name in viruses),
            }
        )
    candidates.sort(key=lambda item: (item["family"].lower(), item["vector"].lower()))
    unique_candidates = [item for item in candidates if item["unique"]]
    dpv_candidates = [item for item in unique_candidates if item["in_dpv"]]
    if len(dpv_candidates) >= n:
        pool = dpv_candidates
    elif len(unique_candidates) >= n:
        pool = unique_candidates
    else:
        pool = candidates
    selected = sample_items(
        pool, n, rng, key=lambda item: (item["family"].lower(), item["vector"].lower())
    )

    records: List[Dict[str, Any]] = []
    for item in selected:
        family, vector, viruses = item["family"], item["vector"], item["viruses"]
        records.append(
            {
                "id": "",
                "task_type": "multi_hop",
                "difficulty": "hard",
                "question": (
                    "Name a virus in the family %s that is transmitted by %s and "
                    "has at least one structure record in the platform's structure "
                    "index." % (family, vector)
                ),
                "gold_answer": viruses[0],
                "acceptable_answers": viruses,
                "required_entities": [family, vector, viruses[0]],
                "source_files": [
                    "data/site/Plant_Virus_Ref.Info.tsv",
                    "src/tools/plant_insect/virus_vector_host.tsv",
                    "src/tools/uniprot_structures/structures_index.tsv",
                ],
                "formalization": {
                    "family": family,
                    "vector": vector,
                    "relation": (
                        "virus_in_family_transmitted_by_with_structure"
                    ),
                    "valid_viruses": viruses,
                },
                "unanswerable": False,
            }
        )
    meta = {
        "multihop_pairs": len(pairs),
        "multihop_unique_pairs": len(unique_candidates),
    }
    return records, meta


def build_unanswerable(
    ref: Dict[str, Dict[str, Any]],
    vector_host: Dict[str, Dict[str, Any]],
    structures: Dict[str, Dict[str, Any]],
    onekp_rows: List[Dict[str, str]],
    dpv: set,
    rng: random.Random,
    n: int = N_UNANSWERABLE,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    known = set(ref) | set(vector_host) | set(structures) | set(dpv)
    for row in onekp_rows:
        virus = (row.get("virus") or "").strip()
        if virus:
            known.add(norm_name(virus))

    genus_counts: Counter = Counter()
    for entry in ref.values():
        if entry.get("genus"):
            genus_counts[entry["genus"]] += 1
    genera = [
        genus for genus, count in genus_counts.most_common()
        if is_clean_name(genus) and count >= 5
    ]

    candidates: List[str] = []
    for genus in genera:
        for epithet in FAKE_EPITHETS:
            fake = "%s %s" % (genus, epithet)
            key = norm_name(fake)
            if not key or key in known:
                continue
            if any(key in known_name for known_name in known):
                continue
            candidates.append(fake)
    candidates = dedupe_sorted(candidates)
    selected = sample_items(candidates, n, rng, key=lambda value: value.lower())

    records: List[Dict[str, Any]] = []
    for index, fake in enumerate(selected):
        if index % 2 == 0:
            question = (
                "According to the platform's reference taxonomy, which family "
                "does %s belong to?" % fake
            )
            relation = "family_of"
            difficulty = "hard"
        else:
            question = (
                "Which host plants and vectors are recorded for %s in "
                "the platform's virus-vector-host table?" % fake
            )
            relation = "host_vector_of"
            difficulty = "medium"
        records.append(
            {
                "id": "",
                "task_type": "unanswerable",
                "difficulty": difficulty,
                "question": question,
                "gold_answer": REFUSAL_ANSWER,
                "acceptable_answers": [
                    "No evidence in the database",
                    "not found",
                    "not recorded",
                    "no record",
                    "insufficient evidence",
                    "no information",
                    "unknown",
                ],
                "required_entities": [fake],
                "source_files": [
                    "data/site/Plant_Virus_Ref.Info.tsv",
                    "src/tools/plant_insect/virus_vector_host.tsv",
                    "src/tools/uniprot_structures/structures_index.tsv",
                    "src/tools/onekp_virus/virus_host_full_analysis.csv",
                ],
                "formalization": {
                    "subject": fake,
                    "relation": relation,
                    "expected": "refusal_no_evidence",
                },
                "unanswerable": True,
            }
        )
    meta = {
        "unanswerable_candidates": len(candidates),
        "unanswerable_genera": len(genera),
    }
    return records, meta


# ---------------------------------------------------------------------------
# Assembly
# ---------------------------------------------------------------------------

def assign_ids(records: List[Dict[str, Any]]) -> None:
    prefixes = {
        "taxonomy": "tax",
        "host_vector": "hv",
        "structures": "str",
        "onekp_association": "okp",
        "multi_hop": "mh",
        "unanswerable": "una",
    }
    counters: Counter = Counter()
    for record in records:
        task_type = record["task_type"]
        counters[task_type] += 1
        record["id"] = "%s-%03d" % (prefixes[task_type], counters[task_type])


def interleave(by_type: Dict[str, List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    order = [
        "taxonomy",
        "host_vector",
        "structures",
        "onekp_association",
        "multi_hop",
        "unanswerable",
    ]
    out: List[Dict[str, Any]] = []
    maximum = max((len(by_type.get(task_type, [])) for task_type in order), default=0)
    for index in range(maximum):
        for task_type in order:
            items = by_type.get(task_type, [])
            if index < len(items):
                out.append(items[index])
    return out


def hygiene(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    ids = Counter(record["id"] for record in records)
    questions = Counter(norm_name(record["question"]) for record in records)
    duplicate_ids = sorted([key for key, count in ids.items() if count > 1])
    duplicate_questions = sorted(
        [key for key, count in questions.items() if count > 1]
    )
    empty_gold = [record["id"] for record in records if not record["gold_answer"].strip()]
    empty_entities = [
        record["id"] for record in records if not record["required_entities"]
    ]
    unanswerable_mismatch = [
        record["id"]
        for record in records
        if bool(record["unanswerable"]) != (record["task_type"] == "unanswerable")
    ]
    return {
        "duplicate_ids": duplicate_ids,
        "duplicate_questions": duplicate_questions,
        "empty_gold": empty_gold,
        "empty_required_entities": empty_entities,
        "unanswerable_flag_mismatch": unanswerable_mismatch,
    }


def write_summary(
    path: Path,
    records: List[Dict[str, Any]],
    meta: Dict[str, Any],
    seed: int,
) -> None:
    counts = Counter(record["task_type"] for record in records)
    difficulties = Counter(record["difficulty"] for record in records)
    source_counts: Counter = Counter()
    for record in records:
        for source in record["source_files"]:
            source_counts[source] += 1

    lines: List[str] = []
    lines.append("# Agent benchmark dataset summary")
    lines.append("")
    lines.append("Generated: %s UTC" % datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"))
    lines.append("")
    lines.append("- Seed: `%d`" % seed)
    lines.append("- Total questions: **%d**" % len(records))
    lines.append("- Dataset file: `src/tools/agent_benchmark/dataset.jsonl`")
    lines.append("- Question families: %d" % len(counts))
    lines.append("")
    lines.append("## Counts by task type")
    lines.append("")
    lines.append("| Task type | N | Easy | Medium | Hard |")
    lines.append("|---|---:|---:|---:|---:|")
    for task_type in TASK_TYPES:
        subset = [record for record in records if record["task_type"] == task_type]
        if not subset:
            continue
        mix = Counter(record["difficulty"] for record in subset)
        lines.append(
            "| `%s` | %d | %d | %d | %d |"
            % (
                task_type,
                len(subset),
                mix.get("easy", 0),
                mix.get("medium", 0),
                mix.get("hard", 0),
            )
        )
    lines.append("| **total** | **%d** | **%d** | **%d** | **%d** |" % (
        len(records),
        difficulties.get("easy", 0),
        difficulties.get("medium", 0),
        difficulties.get("hard", 0),
    ))
    lines.append("")
    lines.append("## Source coverage")
    lines.append("")
    lines.append("| Source file | Questions citing it |")
    lines.append("|---|---:|")
    for source, count in sorted(source_counts.items()):
        lines.append("| `%s` | %d |" % (source, count))
    lines.append("")
    lines.append("## Candidate pools")
    lines.append("")
    for key, value in meta.items():
        if isinstance(value, dict):
            lines.append("- `%s`: `%s`" % (key, json.dumps(value, ensure_ascii=False, sort_keys=True)))
        else:
            lines.append("- `%s`: `%s`" % (key, value))
    lines.append("")
    lines.append("## Example per task type")
    lines.append("")
    for task_type in TASK_TYPES:
        subset = [record for record in records if record["task_type"] == task_type]
        if not subset:
            lines.append("### `%s`" % task_type)
            lines.append("")
            lines.append("_No records generated (source missing or empty candidate pool)._")
            lines.append("")
            continue
        record = subset[0]
        lines.append("### `%s`" % task_type)
        lines.append("")
        lines.append("- ID: `%s`" % record["id"])
        lines.append("- Difficulty: `%s`" % record["difficulty"])
        lines.append("- Question: %s" % record["question"])
        lines.append("- Gold: %s" % record["gold_answer"])
        lines.append("- Acceptable: %s" % "; ".join(record["acceptable_answers"][:6]))
        lines.append("- Required entities: %s" % "; ".join(record["required_entities"]))
        lines.append("- Sources: %s" % ", ".join("`%s`" % s for s in record["source_files"]))
        lines.append("- Formalization: `%s`" % json.dumps(record["formalization"], ensure_ascii=False, sort_keys=True))
        lines.append("")
    lines.append("## Hygiene checks")
    lines.append("")
    checks = hygiene(records)
    lines.append("- Duplicate IDs: %d" % len(checks["duplicate_ids"]))
    lines.append("- Duplicate questions (normalized): %d" % len(checks["duplicate_questions"]))
    lines.append("- Empty gold answers: %d" % len(checks["empty_gold"]))
    lines.append("- Empty required-entity lists: %d" % len(checks["empty_required_entities"]))
    lines.append("- Unanswerable flag mismatches: %d" % len(checks["unanswerable_flag_mismatch"]))
    lines.append("")
    lines.append("## Generation notes and limitations")
    lines.append("")
    lines.append(
        "- Taxonomy gold comes from `VMR_Family` / `VMR_Genus` in the reference "
        "table.  Subject names are preferentially sampled from viruses that also "
        "have a DPV markdown document (`src/knowledge/rag/databases/dpv_md`), which "
        "improves answerability by the deployed knowledge stack; the gold taxon "
        "still comes only from `Plant_Virus_Ref.Info.tsv`."
    )
    lines.append(
        "- Host/vector gold is the deduplicated set of `Virus Host` and `Vector` "
        "values for a virus in `virus_vector_host.tsv`.  Redundant-looking "
        "pairs such as `Vitis` + `Vitis vinifera` are kept because both are "
        "genuine rows; viruses with 2-6 total entities are preferred.  The "
        "multi-hop task separately prefers organism-level vectors so that "
        "`transmitted by <V>` names a vector rather than a whole family."
    )
    lines.append(
        "- Structure counts are `len(unique pdb_ids) + len(unique afdb_model) + "
        "len(unique rvpsd_model)` aggregated over strain rows of the same base "
        "virus name.  BFVD and self-fold models are excluded."
    )
    lines.append(
        "- OneKP categories are used verbatim: `Novel association`, "
        "`Known (host match)`, `Extended (same genus)`, `Extended (same family)`."
    )
    lines.append(
        "- Multi-hop questions require a family (reference table), a vector "
        "(vector-host table), and at least one structure record (structure "
        "index).  Unique-answer pairs are preferred; if several viruses satisfy "
        "the same pair, every valid virus is listed in `acceptable_answers`."
    )
    lines.append(
        "- Unanswerable questions use real genus names plus invented epithets.  "
        "Each fake binomial is checked against all structured name sets and the "
        "DPV corpus; absence is a data-level check, not an LLM judgement."
    )
    lines.append(
        "- `Plant_Virus_Full.Info.tsv` is intentionally not loaded: it is a "
        "large record-level table and the reference-level facts above are "
        "sufficient.  Its headline count is read from `data/site/NUMBERS.md` "
        "when available."
    )
    lines.append(
        "- Species-level primer questions are not generated because "
        "`src/tools/virus_primer/primer_database.db` may not exist locally; the primer "
        "summary totals are recorded as metadata only."
    )
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out-dir",
        default=str(Path(__file__).resolve().parent),
        help="Directory for dataset.jsonl and dataset_summary.md",
    )
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--taxonomy-family", type=int, default=N_TAXONOMY_FAMILY)
    parser.add_argument("--taxonomy-genus", type=int, default=N_TAXONOMY_GENUS)
    parser.add_argument("--host-vector", type=int, default=N_HOST_VECTOR)
    parser.add_argument("--structures", type=int, default=N_STRUCTURES)
    parser.add_argument("--onekp", type=int, default=N_ONEKP)
    parser.add_argument("--multihop", type=int, default=N_MULTIHOP)
    parser.add_argument("--unanswerable", type=int, default=N_UNANSWERABLE)
    args = parser.parse_args(argv)

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    dataset_path = out_dir / "dataset.jsonl"
    summary_path = out_dir / "dataset_summary.md"

    dpv = load_dpv_names()
    ref, ref_raw = load_ref(REF_INFO)
    vector_host, vector_raw = load_vector_host(VECTOR_HOST)
    structures, structure_raw = load_structures(STRUCTURES)
    onekp_rows, onekp_raw = load_onekp(ONEKP)

    by_type: Dict[str, List[Dict[str, Any]]] = {}
    meta: Dict[str, Any] = {
        "dpv_documents": len(dpv),
        "reference_records": ref_raw,
        "vector_host_records": vector_raw,
        "structure_records": structure_raw,
        "onekp_records": onekp_raw,
        "numbers_md": load_numbers(),
        "primer_summary": load_primer_summary(),
        "primer_db_present": PRIMER_DB.is_file(),
        "full_info_loaded": False,
    }

    taxonomy, taxonomy_meta = build_taxonomy(
        ref, dpv, random.Random(args.seed + 1),
        n_family=args.taxonomy_family, n_genus=args.taxonomy_genus,
    )
    by_type["taxonomy"] = taxonomy
    meta.update(taxonomy_meta)

    host_vector, host_meta = build_host_vector(
        vector_host, dpv, random.Random(args.seed + 2),
        n=args.host_vector,
    )
    by_type["host_vector"] = host_vector
    meta.update(host_meta)

    structure_questions, structure_meta = build_structures(
        structures, ref, dpv, random.Random(args.seed + 3),
        n=args.structures,
    )
    by_type["structures"] = structure_questions
    meta.update(structure_meta)

    onekp, onekp_meta = build_onekp(
        onekp_rows, dpv, random.Random(args.seed + 4),
        n=args.onekp,
    )
    by_type["onekp_association"] = onekp
    meta.update(onekp_meta)

    multihop, multihop_meta = build_multihop(
        vector_host, ref, structures, dpv, random.Random(args.seed + 5),
        n=args.multihop,
    )
    by_type["multi_hop"] = multihop
    meta.update(multihop_meta)

    unanswerable, unanswerable_meta = build_unanswerable(
        ref, vector_host, structures, onekp_rows, dpv, random.Random(args.seed + 6),
        n=args.unanswerable,
    )
    by_type["unanswerable"] = unanswerable
    meta.update(unanswerable_meta)

    # Stable order inside each task family; IDs are assigned after ordering.
    for task_type in TASK_TYPES:
        by_type[task_type].sort(key=lambda record: norm_name(record["question"]))

    records = interleave(by_type)
    assign_ids(records)

    # De-duplicate normalized questions defensively.  The pools are disjoint
    # enough that this should not fire, but a duplicate would waste live calls.
    seen_questions = set()
    unique_records: List[Dict[str, Any]] = []
    for record in records:
        key = norm_name(record["question"])
        if key in seen_questions:
            WARNINGS.append("dropped duplicate question: %s" % record["question"])
            continue
        seen_questions.add(key)
        unique_records.append(record)
    records = unique_records

    with dataset_path.open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    write_summary(summary_path, records, meta, args.seed)

    counts = Counter(record["task_type"] for record in records)
    print("Wrote %s (%d questions)" % (dataset_path, len(records)))
    for task_type in TASK_TYPES:
        print("  %-18s %d" % (task_type, counts.get(task_type, 0)))
    print("Wrote %s" % summary_path)
    checks = hygiene(records)
    if checks["duplicate_ids"] or checks["duplicate_questions"] or checks["empty_gold"]:
        print("HYGIENE WARNINGS:", json.dumps(checks, ensure_ascii=False), file=sys.stderr)
    for warning in WARNINGS:
        print("warning: %s" % warning, file=sys.stderr)
    if len(records) < 120:
        print(
            "warning: only %d questions generated (target 120-200); check source files"
            % len(records),
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
