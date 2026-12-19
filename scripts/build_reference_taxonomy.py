#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the reference-page taxonomy tree from ICTV MSL41 + plant scope.

Inputs (read-only):
  src/db_builder/host_classify/network_audit_20261108/VMR_MSL41.v1.20260729.xlsx
      ICTV Virus Metadata Resource, full ranks:
      Realm > Kingdom > Phylum > Class > Order > Family > Genus > Species
  data/site/species_crosswalk.tsv
      the project's current curated plant-virus scope (via scripts/plant_scope.py)

Output:
  data/site/reference_taxonomy.json
      rooted tree for /reference/segmented.html and /reference/nonsegmented.html
      Node counts are species counts in the plant scope. Species names are
      attached at the deepest node; the browser unions descendants for
      higher-rank clicks.

Taxonomy is NOT a phylogeny. The sidebar says so; do not relabel it as an
evolutionary tree. Ranks follow ICTV MSL41 as published.

Coverage strategy, in order:
  1. exact VMR Species match
  2. VMR Virus name(s) / abbreviation alias match
  3. plant_scope alias -> VMR species match
  4. family-level VMR path (for species not in VMR, e.g. unclassified viruses)
  5. "Unassigned higher ranks" -> family -> genus
  6. "Unassigned / 未定分类" (no family)
Species with family "unclassified X" use X's higher ranks and sit under an
"unclassified X" family node, so they are not silently promoted into X.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import plant_scope as ps  # noqa: E402

VMR_PATH = ROOT / "src/db_builder/host_classify" / "network_audit_20261108" / "VMR_MSL41.v1.20260729.xlsx"
OUT_PATH = ROOT / "data" / "site" / "reference_taxonomy.json"

RANKS = ["realm", "kingdom", "phylum", "class", "order", "family", "genus"]
VMR_FIELDS = ["Realm", "Kingdom", "Phylum", "Class", "Order", "Family", "Genus"]
UNASSIGNED_ROOT = "Unassigned / 未定分类"
UNASSIGNED_HIGHER = "Unassigned higher ranks"
# ICTV realms with no plant-infecting members in this scope. The reference
# table still carries a few of these as sequence contaminants (fish ranavirus,
# tailed phages); they are listed separately, never drawn as plant taxonomy.
NON_PLANT_REALMS = {"Adnaviria", "Duplodnaviria", "Ribozyviria", "Varidnaviria"}


def norm(value: object) -> str:
    s = str(value or "").strip().lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def clean(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip())


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_vmr(path: Path):
    """Return (species_paths, family_paths, name_index, stats).

    species_paths: {vmr_species: [realm, kingdom, phylum, class, order, family, genus]}
    family_paths:  {family: Counter([realm, ..., family])}
    name_index:    {normalised alias: vmr_species}
    """
    try:
        import openpyxl
    except ImportError as exc:  # pragma: no cover - environment guard
        raise SystemExit("openpyxl is required: pip install openpyxl") from exc

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    if "VMR MSL41" not in wb.sheetnames:
        raise SystemExit("VMR MSL41 sheet not found in %s" % path)
    ws = wb["VMR MSL41"]
    header = next(ws.iter_rows(min_row=1, max_row=1, values_only=True))
    col = {clean(h): i for i, h in enumerate(header) if h}
    missing = [f for f in VMR_FIELDS + ["Species"] if f not in col]
    if missing:
        raise SystemExit("VMR sheet is missing columns: %s" % ", ".join(missing))

    species_paths: dict[str, tuple] = {}
    species_counter: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    family_paths: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    name_index: dict[str, str] = {}

    rows = 0
    for row in ws.iter_rows(min_row=2, values_only=True):
        species = clean(row[col["Species"]])
        if not species:
            continue
        rows += 1
        path = tuple(clean(row[col[f]]) for f in VMR_FIELDS)
        species_counter[species][path] += 1
        family = path[5]
        if family:
            family_paths[family][path] += 1

        # Species plus common names / abbreviations as aliases.
        for field in ("Species", "Virus name(s)", "Virus name abbreviation(s)"):
            i = col.get(field)
            if i is None:
                continue
            raw = clean(row[i])
            if not raw:
                continue
            parts = re.split(r"[;；,，]", raw) if field != "Species" else [raw]
            for part in parts:
                part = clean(part)
                k = norm(part)
                if k:
                    name_index.setdefault(k, species)

    for species, counter in species_counter.items():
        species_paths[species] = counter.most_common(1)[0][0]

    stats = {
        "vmr_rows": rows,
        "vmr_species": len(species_paths),
        "vmr_families": len(family_paths),
        "vmr_names_indexed": len(name_index),
    }
    return species_paths, family_paths, name_index, stats


def vmr_path_for_family(family: str, family_paths: dict) -> tuple | None:
    """Resolve a family (including 'unclassified X') to a VMR higher-rank path."""
    family = clean(family)
    if not family or family == "None":
        return None
    if family.startswith("unclassified "):
        parent = clean(family[len("unclassified "):])
        base = family_paths.get(parent)
        if not base:
            return None
        path = list(base.most_common(1)[0][0])
        # Keep realm..order, replace family with the unclassified label.
        path[5] = family
        return tuple(path)
    base = family_paths.get(family)
    if not base:
        return None
    return base.most_common(1)[0][0]


def path_to_nodes(path: tuple, rank_offset: int = 0) -> list[tuple[str, str]]:
    """Turn a VMR path tuple into [(rank, name)] skipping empty ranks."""
    out = []
    for i, (rank, value) in enumerate(zip(RANKS, path)):
        value = clean(value)
        if value:
            out.append((rank, value))
    if not out:
        return [("unassigned", UNASSIGNED_ROOT)]
    if out[0][0] != "realm":
        out.insert(0, ("unassigned", UNASSIGNED_HIGHER))
    return out


def match_species(name: str, scope: dict, name_index: dict, vmr_species: dict):
    """Return (vmr_species_or_None, match_kind)."""
    k = norm(name)
    if k in name_index:
        return name_index[k], "exact"
    canonical = ps.resolve(name)
    aliases = []
    if canonical:
        # plant_scope aliases is alias -> canonical; reverse just for this name.
        aliases = [a for a, c in scope["aliases"].items() if c == canonical]
    for alias in aliases:
        ka = norm(alias)
        if ka in name_index:
            return name_index[ka], "alias"
    # Last chance: normalized canonical itself.
    if canonical and norm(canonical) in name_index:
        return name_index[norm(canonical)], "canonical"
    return None, "none"


def build_tree(scope: dict, vmr_species: dict, family_paths: dict, name_index: dict):
    nodes: dict[tuple, dict] = {}
    matched = collections.Counter()
    unmatched_samples: list[str] = []
    non_plant: list[dict] = []
    unassigned = 0

    def add_path(path_nodes: list[tuple[str, str]], species: str) -> None:
        key_path = []
        for rank, name in path_nodes:
            key_path.append((rank, name))
            key = tuple(key_path)
            node = nodes.get(key)
            if node is None:
                node = {"rank": rank, "name": name, "count": 0, "children": set(), "species": []}
                nodes[key] = node
        for i in range(1, len(path_nodes) + 1):
            nodes[tuple(path_nodes[:i])]["count"] += 1
        nodes[tuple(path_nodes)]["species"].append(species)

    def attach(path_nodes: list[tuple[str, str]], name: str, info: dict, vmr_name: str | None = None) -> bool:
        """Add a species unless its VMR path is a non-plant realm."""
        realm = next((n for r, n in path_nodes if r == "realm"), "")
        if realm in NON_PLANT_REALMS:
            non_plant.append({
                "name": name,
                "realm": realm,
                "family": info.get("family", ""),
                "genus": info.get("genus", ""),
                "vmr_species": vmr_name or "",
            })
            return False
        add_path(path_nodes, name)
        return True

    for name in sorted(scope["species"]):
        info = scope["species"][name]
        vmr_name, kind = match_species(name, scope, name_index, vmr_species)
        if vmr_name:
            matched[kind] += 1
            path_nodes = path_to_nodes(vmr_species[vmr_name])
            # If VMR has no genus, attach at family; if no family, at last rank.
            attach(path_nodes, name, info, vmr_name)
            continue

        fam = clean(info.get("family", ""))
        gen = clean(info.get("genus", ""))
        base = vmr_path_for_family(fam, family_paths)
        if base:
            path_nodes = path_to_nodes(base)
            # path_to_nodes may have appended unassigned; for family paths it
            # already ends at family. Attach genus if scope knows one.
            if gen and path_nodes[-1][0] == "family":
                path_nodes.append(("genus", gen))
            attach(path_nodes, name, info)
            matched["family_path"] += 1
            continue

        if fam:
            path_nodes = [("unassigned", UNASSIGNED_HIGHER), ("family", fam)]
            if gen:
                path_nodes.append(("genus", gen))
            attach(path_nodes, name, info)
            matched["unassigned_family"] += 1
        else:
            attach([("unassigned", UNASSIGNED_ROOT)], name, info)
            unassigned += 1
            if len(unmatched_samples) < 20:
                unmatched_samples.append(name)

    # Serialise nested tree.
    def serialise(key: tuple) -> dict:
        node = nodes[key]
        children = sorted(
            (serialise(k) for k in node["children"]),
            key=lambda c: (-c["count"], c["name"].lower()),
        )
        out = {
            "rank": node["rank"],
            "name": node["name"],
            "count": node["count"],
        }
        if children:
            out["children"] = children
        if node["species"]:
            out["species"] = sorted(node["species"])
        return out

    # Fill children sets from node keys.
    for key in nodes:
        if len(key) > 1:
            nodes[key[:-1]]["children"].add(key)

    roots = sorted(
        (serialise(k) for k in nodes if len(k) == 1),
        key=lambda n: (n["rank"] != "realm", -n["count"], n["name"].lower()),
    )
    return roots, matched, unassigned, unmatched_samples, non_plant


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vmr", default=str(VMR_PATH))
    parser.add_argument("--out", default=str(OUT_PATH))
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    vmr_path = Path(args.vmr)
    if not vmr_path.exists():
        raise SystemExit("VMR file not found: %s" % vmr_path)

    scope = ps.load_scope()
    vmr_species, family_paths, name_index, vmr_stats = load_vmr(vmr_path)
    roots, matched, unassigned, samples, non_plant = build_tree(
        scope, vmr_species, family_paths, name_index
    )

    total = sum(r["count"] for r in roots)
    if total + len(non_plant) != scope["counts"]["species"]:
        raise SystemExit(
            "tree species total %d + non-plant %d != plant scope %d"
            % (total, len(non_plant), scope["counts"]["species"])
        )

    # Make the two "unassigned" buckets self-explanatory in the sidebar.
    for root in roots:
        if root["name"] == UNASSIGNED_ROOT:
            root["reason"] = "no_family"
            root["label_en"] = "No family"
            root["label_zh"] = "未定科"
            root["note"] = (
                "No family-level placement in ICTV MSL41 or the local mapping. "
                "Many are novel or partial sequences; this does not assert that "
                "the virus has no family."
            )
        elif root["name"] == UNASSIGNED_HIGHER:
            root["reason"] = "ictv_no_higher_rank"
            root["label_en"] = "Viroids & satellites"
            root["label_zh"] = "类病毒与卫星"
            root["note"] = (
                "ICTV assigns these families but no realm/kingdom. Empty higher "
                "ranks are an ICTV property, not a missing value here."
            )

    def annotate(nodes):
        for node in nodes:
            if node["name"] == "None":
                node["reason"] = "placeholder_family"
                node["label_en"] = "None (placeholder)"
                node["label_zh"] = "None（占位）"
                node["note"] = (
                    "Source family string is 'None' for 2 species; kept visible "
                    "rather than silently reassigned."
                )
            annotate(node.get("children") or [])

    annotate(roots)

    payload = {
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "scope": "plant_virus",
        "source": {
            "vmr": {
                "path": str(vmr_path.relative_to(ROOT)).replace("\\", "/"),
                "sha256": sha256(vmr_path),
                "bytes": vmr_path.stat().st_size,
            },
            "species_crosswalk": "data/site/species_crosswalk.tsv",
        },
        "ranks": RANKS,
        "counts": {
            "species": total,
            "roots": len(roots),
            "non_plant_excluded": len(non_plant),
            "scope_species": scope["counts"]["species"],
            "matched_vmr_exact": matched["exact"],
            "matched_vmr_alias": matched["alias"] + matched["canonical"],
            "family_path_fallback": matched["family_path"],
            "unassigned_higher_family": matched["unassigned_family"],
            "unassigned_no_family": unassigned,
            **vmr_stats,
        },
        "notes": [
            "ICTV MSL41 taxonomy, not a phylogenetic tree. Branch length and order carry no evolutionary distance.",
            "Counts are species counts in the plant-virus scope, not global isolate counts.",
            "Species with no VMR match use their family's VMR higher-rank path; 'unclassified X' stays a separate family node.",
            "Viroids and satellites with no assigned realm sit under 'Unassigned higher ranks', not under a guessed realm.",
            "Non-plant contaminants are excluded from the tree and listed separately; the reference table still carries them.",
        ],
        "unmatched_samples": samples,
        "non_plant": non_plant,
        "roots": roots,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=1)
    fd, tmp = tempfile.mkstemp(dir=str(out_path.parent), prefix=out_path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.write("\n")
        os.replace(tmp, out_path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise

    if not args.quiet:
        print("wrote %s (%.1f KB)" % (out_path, out_path.stat().st_size / 1024))
        print("species=%d roots=%d exact=%d alias=%d family_fallback=%d unassigned=%d non_plant=%d"
              % (total, len(roots), matched["exact"],
                 matched["alias"] + matched["canonical"],
                 matched["family_path"], unassigned, len(non_plant)))
        for r in roots:
            print("  %-28s %5d  %s" % (r["name"], r["count"], r["rank"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
