#!/usr/bin/env python3
"""Clean the Literature tab dataset and diff live 10,187 vs local 9,958.

Inputs
------
8.plant-insect/_live_lit_ref.json      live snapshot, 10,187 edges, generated 2026-09-13
8.plant-insect/vector_host_lit.json    local rebuild, 9,958 edges, generated 2026-10-26

What this script removes
------------------------
Exactly the three sets requested on 2026-10-27:
  * 24 edges whose evidence sentence directly negates the asserted relation
    (not transmitted / nonhost / unable to infect / detection failed).
  * 50 infects_host edges whose target is an animal or human (cattle, bats,
    humans, mice, ...).
  * 80 infects_host edges whose target is a generic word (plants, plant,
    weeds, plant species, herbaceous plants, crop(s), hosts).
The three sets do not overlap; 154 rows / 153 unique keys are removed.

Outputs (this directory)
-----------------------
removed_contradictions.tsv        24 rows
removed_animal_targets.tsv        50 rows
removed_generic_targets.tsv       80 rows
removed_unique.tsv                154 rows, one per removed source row
vector_host_lit.live.cleaned.json     10,033 rows; original granularity + live n_papers
vector_host_lit.deduped.cleaned.json  9,806 rows; case-insensitive dedup of the cleaned
                                      rows, n_papers summed from live rows, all evidence
                                      and DOIs kept, new-build metadata attached
vector_host_lit.new.cleaned.json      9,805 rows; 2026-10-26 rebuild minus the 153 keys
                                      (kept for comparison; its n_papers is undercounted)
diff_live_vs_new.tsv                  9,958 rows, one per key
diff_redundant_rows.tsv               229 live rows collapsed by the rebuild
diff_summary.json                     machine-readable diff counts
LIT_CLEANUP_DIFF.md                   human-readable report (written by this script)

Run
---
    python analysis/audit_20261027/lit_cleanup/build_cleanup_diff.py
"""

from __future__ import annotations

import csv
import json
import re
from collections import Counter, OrderedDict, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3].parent
LIVE_JSON = ROOT / "8.plant-insect" / "_live_lit_ref.json"
NEW_JSON = ROOT / "8.plant-insect" / "vector_host_lit.json"
OUT = Path(__file__).resolve().parent

# ---------------------------------------------------------------------------
# Classification rules
# ---------------------------------------------------------------------------

CONTRADICTION_PATTERNS = [
    ("negation_not_transmitted", re.compile(
        r"\b(?:not transmitted|no transmission|not a vector)\b", re.I)),
    ("non_host", re.compile(
        r"\b(?:non-?hosts?|not colonized|not susceptible|not a natural host)\b", re.I)),
    ("unable_to_infect_or_move", re.compile(
        r"unable to (?:establish|infect|move|replicate|systemically)", re.I)),
    ("failed_detection", re.compile(
        r"fail(?:ed|s)? to (?:identify|detect)", re.I)),
    ("host_does_not_support", re.compile(
        r"does not support|did not support", re.I)),
]

ANIMAL_TARGET = re.compile(
    r"\b(cattle|bats?|sheep|goats?|deer|mice|mouse|rats?|humans?|human cells?|"
    r"ruminants?|dogs?|cats?|pigs?|monkeys?|primates?)\b",
    re.I,
)

GENERIC_TARGET = re.compile(
    r"^(plants?|weeds?|crops?|herbaceous plants?|vegetation|host|hosts|species|"
    r"unknown|unspecified|plant species|wild plants?)$",
    re.I,
)

FLAG_FIELDS = [
    "live_row", "category", "subtype", "virus", "relation", "target",
    "n_papers", "pmid", "doi", "year", "evidence",
]


def contradiction_reason(evidence: str) -> str:
    """Return one or more labels if the evidence sentence negates the relation."""
    labels = [name for name, pat in CONTRADICTION_PATTERNS if pat.search(evidence or "")]
    return ";".join(dict.fromkeys(labels))


def edge_key(edge: dict) -> tuple[str, str, str]:
    return (
        (edge.get("virus") or "").strip().lower(),
        edge.get("relation") or "",
        (edge.get("target") or "").strip().lower(),
    )


def uniq(values) -> list[str]:
    """Case-insensitive unique, preserving first spelling and order."""
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        value = (value or "").strip()
        if not value:
            continue
        low = value.lower()
        if low in seen:
            continue
        seen.add(low)
        out.append(value)
    return out


def as_int(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def write_tsv(path: Path, rows: list[dict], fieldnames: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=fieldnames, delimiter="\t", lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(rows)


def stats_for(edges: list[dict], *, source_total: int | None = None,
              removed_rows: int | None = None, removed_keys: int | None = None,
              n_papers_field: str = "n_papers") -> dict:
    stats = {
        "total_edges": len(edges),
        "transmission_edges": sum(1 for e in edges if e.get("relation") == "transmitted_by"),
        "host_edges": sum(1 for e in edges if e.get("relation") == "infects_host"),
        "viruses": len({(e.get("virus") or "").strip() for e in edges}),
        "targets": len({(e.get("target") or "").strip() for e in edges}),
        "papers_primary_unique": len({
            str(e.get("pmid")).strip() for e in edges if str(e.get("pmid") or "").strip()
        }),
        "n_papers_sum": sum(as_int(e.get(n_papers_field)) for e in edges),
    }
    if source_total is not None:
        stats["source_total_edges"] = source_total
    if removed_rows is not None:
        stats["removed_rows"] = removed_rows
    if removed_keys is not None:
        stats["removed_keys"] = removed_keys
    if any("virus_known" in e for e in edges):
        stats["matched_to_curated"] = sum(1 for e in edges if e.get("virus_known"))
    if any("known" in e for e in edges):
        stats["target_in_name_list"] = sum(1 for e in edges if e.get("known"))
    if any("virus_ictv" in e for e in edges):
        stats["with_ictv_name"] = sum(1 for e in edges if e.get("virus_ictv"))
    return stats


# ---------------------------------------------------------------------------
# Load
# ---------------------------------------------------------------------------

live_doc = json.loads(LIVE_JSON.read_text(encoding="utf-8"))
new_doc = json.loads(NEW_JSON.read_text(encoding="utf-8"))
live_edges: list[dict] = live_doc["edges"]
new_edges: list[dict] = new_doc["edges"]
new_by_key = {edge_key(e): e for e in new_edges}

OUT.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# 1. Build the three removal sets (row indices refer to the live snapshot)
# ---------------------------------------------------------------------------

removals: list[dict] = []
for row, edge in enumerate(live_edges):
    categories: list[tuple[str, str]] = []

    reason = contradiction_reason(edge.get("evidence", ""))
    if reason:
        categories.append(("contradiction", reason))

    if edge.get("relation") == "infects_host" and ANIMAL_TARGET.search(edge.get("target", "")):
        categories.append(("animal_human_target", "animal/human target"))

    if edge.get("relation") == "infects_host" and GENERIC_TARGET.match(
        (edge.get("target") or "").strip()
    ):
        categories.append(("generic_target", "generic target"))

    if categories:
        removals.append({"row": row, "edge": edge, "categories": categories})

removed_rows = {item["row"] for item in removals}
removed_keys = {edge_key(item["edge"]) for item in removals}

by_category: dict[str, list[dict]] = defaultdict(list)
for item in removals:
    for category, subtype in item["categories"]:
        edge = item["edge"]
        by_category[category].append({
            "live_row": item["row"],
            "category": category,
            "subtype": subtype,
            "virus": edge.get("virus", ""),
            "relation": edge.get("relation", ""),
            "target": edge.get("target", ""),
            "n_papers": as_int(edge.get("n_papers")),
            "pmid": edge.get("pmid", ""),
            "doi": edge.get("doi", ""),
            "year": edge.get("year", ""),
            "evidence": edge.get("evidence", ""),
        })

write_tsv(OUT / "removed_contradictions.tsv", by_category["contradiction"], FLAG_FIELDS)
write_tsv(OUT / "removed_animal_targets.tsv", by_category["animal_human_target"], FLAG_FIELDS)
write_tsv(OUT / "removed_generic_targets.tsv", by_category["generic_target"], FLAG_FIELDS)

unique_rows = []
for item in sorted(removals, key=lambda x: x["row"]):
    edge = item["edge"]
    unique_rows.append({
        "live_row": item["row"],
        "categories": ";".join(c for c, _ in item["categories"]),
        "subtypes": ";".join(s for _, s in item["categories"]),
        "virus": edge.get("virus", ""),
        "relation": edge.get("relation", ""),
        "target": edge.get("target", ""),
        "n_papers": as_int(edge.get("n_papers")),
        "pmid": edge.get("pmid", ""),
        "doi": edge.get("doi", ""),
        "year": edge.get("year", ""),
        "evidence": edge.get("evidence", ""),
    })
write_tsv(
    OUT / "removed_unique.tsv",
    unique_rows,
    ["live_row", "categories", "subtypes", "virus", "relation", "target",
     "n_papers", "pmid", "doi", "year", "evidence"],
)

# ---------------------------------------------------------------------------
# 2. Cleaned live dataset (original granularity, 10,187 - 154 = 10,033)
# ---------------------------------------------------------------------------

cleaned_live_edges = [
    edge for row, edge in enumerate(live_edges) if row not in removed_rows
]
cleaned_live_stats = stats_for(
    cleaned_live_edges,
    source_total=len(live_edges),
    removed_rows=len(removed_rows),
    removed_keys=len(removed_keys),
)
cleaned_live_stats["note"] = (
    "n_papers_sum sums the per-edge live n_papers; it is not a distinct-paper count. "
    "papers_primary_unique is a lower bound (one primary PMID per edge)."
)

cleaned_live_doc = {
    "generated": live_doc.get("generated"),
    "cleaned": {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source": "_live_lit_ref.json (live snapshot, 10,187 edges)",
        "removed_rows": len(removed_rows),
        "removed_keys": len(removed_keys),
        "categories": {
            "contradiction": len(by_category["contradiction"]),
            "animal_human_target": len(by_category["animal_human_target"]),
            "generic_target": len(by_category["generic_target"]),
        },
        "note": "Removes only the three requested sets; original row granularity and n_papers are preserved.",
    },
    "source_stats": live_doc.get("stats", {}),
    "stats": cleaned_live_stats,
    "edges": cleaned_live_edges,
}
(OUT / "vector_host_lit.live.cleaned.json").write_text(
    json.dumps(cleaned_live_doc, ensure_ascii=False, indent=1),
    encoding="utf-8",
)

# ---------------------------------------------------------------------------
# 3. Corrected deduped + cleaned dataset (9,806 keys)
#    - group the remaining live rows case-insensitively
#    - n_papers = sum of the live rows (fixes the 2026-10-26 rebuild's bug)
#    - keep all evidence / DOI / primary PMIDs
#    - attach virus_ictv / known / virus_known from the rebuild
# ---------------------------------------------------------------------------

groups: "OrderedDict[tuple[str, str, str], list[tuple[int, dict]]]" = OrderedDict()
for row, edge in enumerate(cleaned_live_edges):
    groups.setdefault(edge_key(edge), []).append((row, edge))

deduped_edges: list[dict] = []
for key, rows in groups.items():
    rows.sort(key=lambda item: (-as_int(item[1].get("n_papers")), item[0]))
    representative = rows[0][1]
    n_papers = sum(as_int(edge.get("n_papers")) for _, edge in rows)
    evidence_all = uniq(edge.get("evidence") for _, edge in rows)
    doi_all = uniq(edge.get("doi") for _, edge in rows)
    pmid_all = uniq(str(edge.get("pmid")) for _, edge in rows)
    variants = uniq(f"{edge.get('virus', '')}|{edge.get('target', '')}" for _, edge in rows)

    merged = {
        "virus": representative.get("virus", ""),
        "relation": representative.get("relation", ""),
        "target": representative.get("target", ""),
        "n_papers": n_papers,
        "evidence": representative.get("evidence", ""),
        "doi": representative.get("doi", ""),
        "pmid": representative.get("pmid", ""),
        "year": representative.get("year", ""),
        "evidence_all": evidence_all,
        "doi_all": doi_all,
        "pmid_all": pmid_all,
        "source_rows": len(rows),
        "source_variants": variants,
        "n_papers_source": "sum(live n_papers across merged rows)",
    }

    rebuilt = new_by_key.get(key)
    if rebuilt:
        for field in ("virus_ictv", "known", "virus_known"):
            if field in rebuilt:
                merged[field] = rebuilt[field]

    deduped_edges.append(merged)

deduped_edges.sort(
    key=lambda e: (-as_int(e.get("n_papers")), (e.get("virus") or "").lower(),
                  e.get("relation") or "", (e.get("target") or "").lower())
)
deduped_stats = stats_for(
    deduped_edges,
    source_total=len(live_edges),
    removed_rows=len(removed_rows),
    removed_keys=len(removed_keys),
)
deduped_stats["dedup_groups"] = sum(1 for rows in groups.values() if len(rows) > 1)
deduped_stats["dedup_redundant_rows"] = sum(
    len(rows) - 1 for rows in groups.values() if len(rows) > 1
)
deduped_stats["note"] = (
    "n_papers is the sum of live n_papers for all case variants merged into this key. "
    "papers_primary_unique is the number of distinct primary PMIDs kept in pmid_all."
)

deduped_doc = {
    "generated": datetime.now().date().isoformat(),
    "dedup": {
        "key": "lower(virus)|relation|lower(target)",
        "merged_groups": deduped_stats["dedup_groups"],
        "redundant_rows": deduped_stats["dedup_redundant_rows"],
        "n_papers": "sum of live n_papers across merged rows",
        "primary_citation": "row with the highest n_papers",
        "evidence_all_doi_all_pmid_all": "all unique values across merged rows",
    },
    "cleaned": cleaned_live_doc["cleaned"],
    "source_stats": live_doc.get("stats", {}),
    "stats": deduped_stats,
    "edges": deduped_edges,
}
(OUT / "vector_host_lit.deduped.cleaned.json").write_text(
    json.dumps(deduped_doc, ensure_ascii=False, indent=1),
    encoding="utf-8",
)

# ---------------------------------------------------------------------------
# 4. The 2026-10-26 rebuild minus the 153 flagged keys (for comparison)
# ---------------------------------------------------------------------------

new_cleaned_edges = [edge for edge in new_edges if edge_key(edge) not in removed_keys]
new_cleaned_stats = stats_for(
    new_cleaned_edges,
    source_total=len(new_edges),
    removed_rows=len(removed_rows),
    removed_keys=len(removed_keys),
)
new_cleaned_stats["note"] = (
    "n_papers here comes from the 2026-10-26 rebuild and undercounts merged groups. "
    "Use vector_host_lit.deduped.cleaned.json for corrected support counts."
)
new_cleaned_doc = {
    "generated": new_doc.get("stats", {}).get("generated", ""),
    "cleaned": {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source": "vector_host_lit.json (2026-10-26 rebuild, 9,958 edges)",
        "removed_keys": len(removed_keys),
        "removed_rows": len(removed_rows),
        "note": "The rebuild key-collapses BPMV->soybean to its negative-evidence row; "
                "the live-cleaned deduped file keeps the positive remaining row.",
    },
    "source_stats": new_doc.get("stats", {}),
    "stats": new_cleaned_stats,
    "edges": new_cleaned_edges,
}
(OUT / "vector_host_lit.new.cleaned.json").write_text(
    json.dumps(new_cleaned_doc, ensure_ascii=False, indent=1),
    encoding="utf-8",
)

# ---------------------------------------------------------------------------
# 5. Diff: live 10,187 vs local rebuild 9,958
# ---------------------------------------------------------------------------

live_groups: dict[tuple[str, str, str], list[tuple[int, dict]]] = defaultdict(list)
for row, edge in enumerate(live_edges):
    live_groups[edge_key(edge)].append((row, edge))

assert set(live_groups) == set(new_by_key), (
    f"key sets differ: live_only={len(set(live_groups) - set(new_by_key))}, "
    f"new_only={len(set(new_by_key) - set(live_groups))}"
)

diff_rows: list[dict] = []
for key, rows in live_groups.items():
    rebuilt = new_by_key[key]
    live_sum = sum(as_int(edge.get("n_papers")) for _, edge in rows)
    new_n = as_int(rebuilt.get("n_papers"))

    live_evidence = uniq(edge.get("evidence") for _, edge in rows)
    new_evidence_all = uniq(
        rebuilt.get("evidence_all") or [rebuilt.get("evidence")]
    )
    new_evidence_low = {value.lower() for value in new_evidence_all}
    evidence_missing = sum(1 for value in live_evidence if value.lower() not in new_evidence_low)

    live_dois = uniq(edge.get("doi") for _, edge in rows)
    new_doi_all = uniq(rebuilt.get("doi_all") or [rebuilt.get("doi")])
    new_doi_low = {value.lower() for value in new_doi_all}
    doi_missing = sum(1 for value in live_dois if value.lower() not in new_doi_low)

    diff_rows.append({
        "key_virus": key[0],
        "relation": key[1],
        "key_target": key[2],
        "status": "merged_case_variant" if len(rows) > 1 else "matched_unique",
        "live_rows": len(rows),
        "live_n_papers_sum": live_sum,
        "new_n_papers": new_n,
        "n_papers_delta": new_n - live_sum,
        "live_virus_variants": "|".join(uniq(edge.get("virus") for _, edge in rows)),
        "live_target_variants": "|".join(uniq(edge.get("target") for _, edge in rows)),
        "live_evidence_count": len(live_evidence),
        "new_evidence_all_count": len(new_evidence_all),
        "evidence_missing": evidence_missing,
        "live_doi_count": len(live_dois),
        "new_doi_all_count": len(new_doi_all),
        "doi_missing": doi_missing,
        "new_virus": rebuilt.get("virus", ""),
        "new_target": rebuilt.get("target", ""),
        "new_virus_ictv": rebuilt.get("virus_ictv", ""),
        "new_known": rebuilt.get("known", ""),
        "new_virus_known": rebuilt.get("virus_known", ""),
        "new_primary_pmid": rebuilt.get("pmid", ""),
        "new_primary_doi": rebuilt.get("doi", ""),
        "new_primary_year": rebuilt.get("year", ""),
    })

diff_rows.sort(
    key=lambda row: (row["n_papers_delta"], row["key_virus"], row["relation"], row["key_target"])
)
write_tsv(OUT / "diff_live_vs_new.tsv", diff_rows, list(diff_rows[0].keys()))

# Redundant live rows (one group -> one new row; list every non-representative row)
redundant_rows: list[dict] = []
for key, rows in live_groups.items():
    if len(rows) <= 1:
        continue
    ordered = sorted(rows, key=lambda item: (-as_int(item[1].get("n_papers")), item[0]))
    representative_row, representative_edge = ordered[0]
    rebuilt = new_by_key[key]
    for row, edge in rows:
        if row == representative_row:
            continue
        vcase = (edge.get("virus") or "") != (representative_edge.get("virus") or "")
        tcase = (edge.get("target") or "") != (representative_edge.get("target") or "")
        case_variant = (
            "virus+target" if vcase and tcase
            else "virus" if vcase
            else "target" if tcase
            else "other"
        )
        redundant_rows.append({
            "group_key_virus": key[0],
            "relation": key[1],
            "group_key_target": key[2],
            "live_row": row,
            "virus": edge.get("virus", ""),
            "target": edge.get("target", ""),
            "n_papers": as_int(edge.get("n_papers")),
            "pmid": edge.get("pmid", ""),
            "doi": edge.get("doi", ""),
            "year": edge.get("year", ""),
            "evidence": edge.get("evidence", ""),
            "case_variant": case_variant,
            "group_live_rows": len(rows),
            "group_live_n_papers_sum": sum(as_int(e.get("n_papers")) for _, e in rows),
            "group_new_n_papers": as_int(rebuilt.get("n_papers")),
            "representative_live_row": representative_row,
            "representative_virus": representative_edge.get("virus", ""),
            "representative_target": representative_edge.get("target", ""),
        })

redundant_rows.sort(key=lambda row: (row["group_key_virus"], row["relation"], row["group_key_target"], row["live_row"]))
write_tsv(OUT / "diff_redundant_rows.tsv", redundant_rows, list(redundant_rows[0].keys()))

# Summary
n_papers_counts = Counter()
for row in diff_rows:
    if row["new_n_papers"] == row["live_n_papers_sum"]:
        n_papers_counts["equal"] += 1
    elif row["new_n_papers"] < row["live_n_papers_sum"]:
        n_papers_counts["new_lower"] += 1
    else:
        n_papers_counts["new_higher"] += 1

top_support_loss = sorted(
    [
        {
            "virus": row["key_virus"],
            "relation": row["relation"],
            "target": row["key_target"],
            "live_n_papers_sum": row["live_n_papers_sum"],
            "new_n_papers": row["new_n_papers"],
            "delta": row["n_papers_delta"],
            "live_rows": row["live_rows"],
        }
        for row in diff_rows
        if row["n_papers_delta"] < 0
    ],
    key=lambda item: item["delta"],
)[:20]

field_changes: dict[str, int] = {}
for field in ("virus", "target", "evidence", "doi", "pmid", "year"):
    count = 0
    for key, rows in live_groups.items():
        rebuilt = new_by_key[key]
        representative = sorted(rows, key=lambda item: (-as_int(item[1].get("n_papers")), item[0]))[0][1]
        if str(representative.get(field) or "") != str(rebuilt.get(field) or ""):
            count += 1
    field_changes[field] = count

evidence_hit = sum(
    1 for row in redundant_rows
    if (row["evidence"] or "").strip().lower() in {
        value.lower() for value in uniq(
            new_by_key[(row["group_key_virus"], row["relation"], row["group_key_target"])].get("evidence_all")
            or [new_by_key[(row["group_key_virus"], row["relation"], row["group_key_target"])].get("evidence")]
        )
    }
)
def doi_set_for(key: tuple[str, str, str]) -> set[str]:
    rebuilt = new_by_key[key]
    return {
        value.lower()
        for value in uniq(list(rebuilt.get("doi_all") or []) + [rebuilt.get("doi")])
    }

redundant_doi_nonempty = [row for row in redundant_rows if (row["doi"] or "").strip()]
doi_hit = sum(
    1 for row in redundant_doi_nonempty
    if (row["doi"] or "").strip().lower() in doi_set_for(
        (row["group_key_virus"], row["relation"], row["group_key_target"])
    )
)
doi_missing_examples = [
    {
        "live_row": row["live_row"],
        "virus": row["virus"],
        "target": row["target"],
        "doi": row["doi"],
        "pmid": row["pmid"],
    }
    for row in redundant_doi_nonempty
    if (row["doi"] or "").strip().lower() not in doi_set_for(
        (row["group_key_virus"], row["relation"], row["group_key_target"])
    )
]
doi_empty_examples = [
    {
        "live_row": row["live_row"],
        "virus": row["virus"],
        "target": row["target"],
        "pmid": row["pmid"],
    }
    for row in redundant_rows
    if not (row["doi"] or "").strip()
]
doi_field_change_examples = []
for key, rows in live_groups.items():
    representative = sorted(
        rows, key=lambda item: (-as_int(item[1].get("n_papers")), item[0])
    )[0][1]
    rebuilt = new_by_key[key]
    if str(representative.get("doi") or "") != str(rebuilt.get("doi") or ""):
        doi_field_change_examples.append({
            "virus": representative.get("virus", ""),
            "relation": representative.get("relation", ""),
            "target": representative.get("target", ""),
            "live_doi": representative.get("doi", ""),
            "new_doi": rebuilt.get("doi", ""),
            "pmid": representative.get("pmid", ""),
        })

new_n_papers_dist = Counter(as_int(edge.get("n_papers")) for edge in new_edges)

summary = {
    "generated_at": datetime.now().isoformat(timespec="seconds"),
    "inputs": {
        "live": str(LIVE_JSON.relative_to(ROOT)),
        "new": str(NEW_JSON.relative_to(ROOT)),
    },
    "live": {
        "total_edges": len(live_edges),
        "unique_keys": len(live_groups),
        "source_papers_stat": live_doc.get("stats", {}).get("papers"),
    },
    "new": {
        "total_edges": len(new_edges),
        "unique_keys": len(new_by_key),
        "stats": new_doc.get("stats", {}),
    },
    "diff": {
        "matched_keys": len(live_groups),
        "live_only_keys": len(set(live_groups) - set(new_by_key)),
        "new_only_keys": len(set(new_by_key) - set(live_groups)),
        "duplicate_groups": sum(1 for rows in live_groups.values() if len(rows) > 1),
        "redundant_rows": len(redundant_rows),
        "n_papers": dict(n_papers_counts),
        "new_n_papers_distribution": dict(sorted(new_n_papers_dist.items())),
        "new_n_papers_eq_1": sum(1 for edge in new_edges if as_int(edge.get("n_papers")) == 1),
        "top_support_loss": top_support_loss,
        "redundant_evidence_in_new": evidence_hit,
        "redundant_evidence_missing": len(redundant_rows) - evidence_hit,
        "redundant_doi_nonempty": len(redundant_doi_nonempty),
        "redundant_doi_nonempty_missing": len(doi_missing_examples),
        "redundant_doi_empty": len(doi_empty_examples),
        "redundant_doi_in_new": doi_hit,
        "redundant_doi_missing": len(doi_missing_examples),
        "doi_missing_examples": doi_missing_examples,
        "doi_empty_examples": doi_empty_examples,
        "doi_field_change_examples": doi_field_change_examples,
        "support_mentions": {
            "live": sum(as_int(edge.get("n_papers")) for edge in live_edges),
            "new": sum(as_int(edge.get("n_papers")) for edge in new_edges),
            "deduped_cleaned": deduped_stats["n_papers_sum"],
            "new_cleaned": new_cleaned_stats["n_papers_sum"],
        },
        "field_changes_vs_live_representative": field_changes,
    },
    "cleanup": {
        "contradictions": len(by_category["contradiction"]),
        "animal_human_targets": len(by_category["animal_human_target"]),
        "generic_targets": len(by_category["generic_target"]),
        "removed_rows": len(removed_rows),
        "removed_keys": len(removed_keys),
        "overlap_rows": len(by_category["contradiction"]) + len(by_category["animal_human_target"])
                        + len(by_category["generic_target"]) - len(removed_rows),
        "cleaned_live_rows": len(cleaned_live_edges),
        "deduped_cleaned_rows": len(deduped_edges),
        "new_cleaned_rows": len(new_cleaned_edges),
    },
}
(OUT / "diff_summary.json").write_text(
    json.dumps(summary, ensure_ascii=False, indent=2),
    encoding="utf-8",
)

# ---------------------------------------------------------------------------
# 6. Human-readable report
# ---------------------------------------------------------------------------

def fmt_delta(value: int) -> str:
    return f"{value:+d}" if value else "0"


top_loss_lines = "\n".join(
    f"| {item['virus']} | {item['relation']} | {item['target']} | "
    f"{item['live_n_papers_sum']} | {item['new_n_papers']} | {fmt_delta(item['delta'])} |"
    for item in top_support_loss[:12]
)

missing_doi_lines = "\n".join(
    f"- live row {item['live_row']}: `{item['virus']}` → `{item['target']}` "
    f"DOI `{item['doi']}` (PMID {item['pmid']})"
    for item in doi_missing_examples
) or "- 无"

doi_empty_lines = "\n".join(
    f"- live row {item['live_row']}: `{item['virus']}` → `{item['target']}` "
    f"(PMID {item['pmid']})"
    for item in doi_empty_examples
) or "- 无"

if doi_field_change_examples:
    _ex = doi_field_change_examples[0]
    doi_field_change_line = (
        f"`{_ex['virus']}` → `{_ex['target']}`：live DOI "
        f"`{_ex['live_doi'] or '（空）'}` → 新版 `{_ex['new_doi'] or '（空）'}`"
    )
else:
    doi_field_change_line = "无"

support_live = sum(as_int(edge.get("n_papers")) for edge in live_edges)
support_new = sum(as_int(edge.get("n_papers")) for edge in new_edges)
support_deduped = deduped_stats["n_papers_sum"]
support_new_cleaned = new_cleaned_stats["n_papers_sum"]
support_gap = support_deduped - support_new_cleaned

report = f"""# Literature 数据清理与新老版本 diff（2026-10-27）

## 结论

1. **清理**：按要求删除 24 条矛盾边、50 条动物/人靶标边、80 条泛称靶标边。三类互不重叠，共 **154 行 / 153 个键**。清理后：
   - 保持原粒度：**10,033 行** → `vector_host_lit.live.cleaned.json`
   - 大小写去重 + 修正 `n_papers`：**9,806 行** → `vector_host_lit.deduped.cleaned.json`（推荐作为上线候选）
   - 新版直接清理：**9,805 行** → `vector_host_lit.new.cleaned.json`（保留用于对比）
2. **Diff**：本地新版 9,958 条与线上 10,187 条是**同一组关系键**，不是两套数据。
   - 9,958 个键全部匹配，**0 个新增键、0 个丢失键**。
   - 线上多出的 229 行全部是**大小写变体重复**（223 组），新版把它们合并成一行。
   - 新版的关系键没有变化，变化在 `virus_ictv` / `known` / `virus_known` 元数据和 `n_papers`。
3. **重要 bug**：新版 9,958 条的 `n_papers` **不能用于表示支持论文数**。
   - 9,735/9,958 条边的 `n_papers = 1`。
   - 1,183 个键的新版 `n_papers` 小于线上合计；0 个大于。
   - 原因：`build_lit_edges.py` 的 `_add()` 只把每条输入行的**主 PMID** 放进 `_papers`，没有累加该行的 `n_papers`。线上 JSON 每条边只存一个主 PMID，所以合并后旧行里的其余支持论文全部丢失。
   - 典型：TYLCV → tomato 从 67 掉到 1；RSV → rice 从 70 掉到 3；TMV → *N. benthamiana* 从 52 掉到 1。
   - 新版 `n_papers` 分布：{dict(sorted(new_n_papers_dist.items()))}。它只等于“合并进来的输入行数”，不是支持论文数。
   - 新版 `papers` 统计（4,687）也因此低于线上（6,205），是同一原因。
   - 全库 `n_papers` 合计：线上 {support_live:,}；新版 {support_new:,}；清理后 deduped **{support_deduped:,}** vs new.cleaned **{support_new_cleaned:,}**（新版少记 **{support_gap:,}** 次支持）。

## 1. 清理明细

| 类别 | 行数 | 判定 |
|---|---:|---|
| 矛盾边 | {len(by_category['contradiction'])} | 证据句含 not transmitted / nonhost / unable to infect / detection failed 等 |
| 动物/人靶标 | {len(by_category['animal_human_target'])} | `infects_host` 的 target 命中 cattle/bats/humans/mice/... |
| 泛称靶标 | {len(by_category['generic_target'])} | `infects_host` 的 target 为 plants/plant/weeds/plant species/... |
| **合计（去重）** | **{len(removed_rows)}** | 153 个唯一键；`viroids → plants` 一行两变体；`BPMV → soybean` 只删阴性那一行 |

> 删除口径是“证据句与断言相反 / 靶标类型不属于植物宿主 / 靶标为泛称”，不等于原关系一定为假（例如 CTV → sour orange 可能涉及株系差异，BPMV → soybean 另有阳性证据）。台账保留 `live_row`、PMID、DOI、evidence，可逐条回滚。

逐条台账：

- `removed_contradictions.tsv`（24）
- `removed_animal_targets.tsv`（50）
- `removed_generic_targets.tsv`（80）
- `removed_unique.tsv`（154，含 `categories` / `subtypes`）

清理后统计：

| 文件 | 行数 | transmission | host | viruses | targets |
|---|---:|---:|---:|---:|---:|
| live 原快照 | 10,187 | 1,605 | 8,582 | 3,568 | 3,711 |
| live.cleaned | {cleaned_live_stats['total_edges']:,} | {cleaned_live_stats['transmission_edges']:,} | {cleaned_live_stats['host_edges']:,} | {cleaned_live_stats['viruses']:,} | {cleaned_live_stats['targets']:,} |
| deduped.cleaned（修正 n_papers） | {deduped_stats['total_edges']:,} | {deduped_stats['transmission_edges']:,} | {deduped_stats['host_edges']:,} | {deduped_stats['viruses']:,} | {deduped_stats['targets']:,} |
| new.cleaned（保留 bug 口径） | {new_cleaned_stats['total_edges']:,} | {new_cleaned_stats['transmission_edges']:,} | {new_cleaned_stats['host_edges']:,} | {new_cleaned_stats['viruses']:,} | {new_cleaned_stats['targets']:,} |

> 为什么 deduped.cleaned 是 9,806 而 new.cleaned 是 9,805：`BPMV → soybean` 在线上有两条证据（一条“failed to identify BPMV”的阴性句、一条阳性句）。只删阴性行后，deduped 版保留了阳性行；新版在合并时只剩阴性句，按 153 个键整键删除后该关系消失。这不是数据丢失，而是新版合并策略的副作用，建议人工复核这一条。
>
> 清理后剩余 **{deduped_stats['dedup_groups']} 个重复组 / {deduped_stats['dedup_redundant_rows']} 条重复行**，`deduped.cleaned.json` 已合并；`live.cleaned.json` 保留原粒度。
>
> 按行删除涉及 153 个键；最终 `live.cleaned.json` / `deduped.cleaned.json` 少 152 个键（BPMV 保留阳性行），`new.cleaned.json` 少 153 个键（BPMV 整键消失）。

## 2. 新旧逐条 diff

| 指标 | 数值 |
|---|---:|
| 线上总行数 | 10,187 |
| 线上唯一键（大小写不敏感） | 9,958 |
| 新版总行数 | 9,958 |
| 匹配键 | 9,958 |
| 仅线上有 | 0 |
| 仅新版有 | 0 |
| 重复组 | 223 |
| 被合并的线上重复行 | 229 |

`n_papers` 对比：

- 相等：8,775 个键
- 新版更小：1,183 个键
- 新版更大：0
- 新版 `n_papers = 1`：9,735 / 9,958

支持数损失最大的边：

| 病毒 | 关系 | 靶标 | 线上 n_papers | 新版 n_papers | 差 |
|---|---|---|---:|---:|---:|
{top_loss_lines}

证据/DOI 保留：

- 229 条被合并的重复行中，证据句在 `evidence_all` 中保留 **{evidence_hit}/229**，缺失 **{len(redundant_rows) - evidence_hit}**。
- DOI：229 条中 **{len(redundant_doi_nonempty)} 条原本有 DOI，非空 DOI 丢失 {len(doi_missing_examples)} 条**；其余 **{len(doi_empty_examples)} 条原记录本身没有 DOI**：
{doi_empty_lines}

字段变化（每个键的“最强行” vs 新版代表行）：

- `virus` 大小写变化：{field_changes['virus']}
- `target` 大小写变化：{field_changes['target']}
- 主 `evidence` 变化：{field_changes['evidence']}
- 主 `doi` 变化：{field_changes['doi']}
- 主 `pmid` 变化：{field_changes['pmid']}
- 主 `year` 变化：{field_changes['year']}

> 新版的主引用选择是对的：9,958 个键里，主 `evidence` / `pmid` / `year` 与线上最强行一致；只有 {field_changes['doi']} 个键的主 DOI 不同——{doi_field_change_line}。229 条重复行的 evidence 全部保留，{len(redundant_doi_nonempty)} 条非空 DOI 也全部保留；{len(doi_empty_examples)} 条原记录本身没有 DOI。真正的问题仍然是 `n_papers` 被压低，而不是引用句选错。

新版真正有价值的改进：

- `virus_ictv`：原新版 6,991 条边有 ICTV 名；清理后 deduped 版 {deduped_stats['with_ictv_name']:,} 条。
- `virus_known`：原新版 6,113 条边的病毒端能 join 上 curated 库（61.4%）；清理后 deduped 版 {deduped_stats['matched_to_curated']:,} 条。
- `known`：原新版 2,089 条边的 target 命中 curated VH 名录；清理后 deduped 版 {deduped_stats['target_in_name_list']:,} 条。
- `evidence_all` / `doi_all`：229 条重复行的 evidence 全部保留；{len(redundant_doi_nonempty)} 条非空 DOI 全部保留，{len(doi_empty_examples)} 条原记录本身无 DOI。

## 3. 建议

1. **不要把 2026-10-26 的 9,958 版直接上线**：关系键没问题，但 `n_papers` 会把 67 篇支持的边显示成 1 篇，对外是严重误导。
2. **修 `build_lit_edges.py`**：在 `_add()` 里改为 `ent["n_papers"] += int(ed.get("n_papers") or 0)`（或输出 `pmid_all` 后再按 distinct PMID 计数），不要只数主 PMID。
3. **上线候选**：`vector_host_lit.deduped.cleaned.json`（9,806 条）已经同时做到：
   - 删除三类问题边；
   - 大小写去重；
   - `n_papers` 按线上原值求和；
   - 保留 `evidence_all` / `doi_all` / `pmid_all`；
   - 附带新版 `virus_ictv` / `known` / `virus_known` 元数据。
4. **仍需人工复核的同类问题**（本次未删，避免超出“24+50+80”的范围）：
   - `transmitted_by` 里指向动物/人的 12 条（Rabies → bats/dogs/cats 等）；
   - `infects_host` 里指向媒介的 12 条（如 TSWV → *Frankliniella occidentalis*，这是媒介被感染，不是植物宿主）；
   - `Aphids (unspecified)` / `Whiteflies (unspecified)` 等泛称媒介边（约 300+ 条），建议在 UI 上单独标记，不要和物种级媒介混在一起。

## 4. 文件

| 文件 | 内容 |
|---|---|
| `removed_contradictions.tsv` | 24 条矛盾边 |
| `removed_animal_targets.tsv` | 50 条动物/人靶标边 |
| `removed_generic_targets.tsv` | 80 条泛称靶标边 |
| `removed_unique.tsv` | 154 条去重删除台账 |
| `vector_host_lit.live.cleaned.json` | 10,033 行，原粒度清理版 |
| `vector_host_lit.deduped.cleaned.json` | 9,806 行，去重 + 修正 `n_papers` + 清理（推荐） |
| `vector_host_lit.new.cleaned.json` | 9,805 行，新版直接清理（保留 bug 口径，用于对比） |
| `diff_live_vs_new.tsv` | 9,958 个键的逐条 diff |
| `diff_redundant_rows.tsv` | 229 条被合并的线上重复行 |
| `diff_summary.json` | 机器可读汇总 |

## 5. 复现

```bash
python analysis/audit_20261027/lit_cleanup/build_cleanup_diff.py
```

脚本只读两个输入 JSON，所有输出写在本目录；不修改线上文件、不修改 `8.plant-insect/vector_host_lit.json`。
"""

(OUT / "LIT_CLEANUP_DIFF.md").write_text(report, encoding="utf-8")

print(json.dumps({
    "output_dir": str(OUT),
    "removed": summary["cleanup"],
    "diff": {k: v for k, v in summary["diff"].items()
             if k not in ("top_support_loss", "doi_missing_examples",
                          "doi_empty_examples", "doi_field_change_examples")},
}, ensure_ascii=False, indent=2))
