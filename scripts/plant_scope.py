# -*- coding: utf-8 -*-
"""Plant-virus scope for the PVDB pipeline.

Scope is the project's curated plant-virus species base, not all of ICTV:

  data/site/species_crosswalk.tsv        curated species list (authoritative)
  data/site/nonplant_species.tsv         79 animal contaminants, excluded

Taxonomy is resolved in this order, first non-empty wins:

  1. data/site/plant_virus_taxonomy_crosswalk.tsv   Family / Genus / Genome
  2. data/site/virus_directory.json                 family / genus
  3. data/site/Plant_Virus_Ref.Info.tsv             VMR_Family / VMR_Genus

A species whose taxonomy cannot be resolved is kept with ``family=""`` and
``genus=""`` and flagged ``taxonomy_missing=True``. Nothing is dropped
silently: callers that group by family must put these under an explicit
"unassigned" bucket.

Usage from another script (``scripts/`` is not a package)::

    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import plant_scope

    names = plant_scope.plant_species()
    fam = plant_scope.family_of("Tomato yellow leaf curl virus")

CLI::

    python scripts/plant_scope.py summary
    python scripts/plant_scope.py summary --json
    python scripts/plant_scope.py species
    python scripts/plant_scope.py families
    python scripts/plant_scope.py genera
"""
from __future__ import annotations

import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "site"

CROSSWALK = DATA / "species_crosswalk.tsv"
NONPLANT = DATA / "nonplant_species.tsv"
TAX_CROSSWALK = DATA / "plant_virus_taxonomy_crosswalk.tsv"
DIRECTORY = DATA / "virus_directory.json"
REF_INFO = DATA / "Plant_Virus_Ref.Info.tsv"
ALIASES = DATA / "species_aliases.tsv"

_CACHE: dict | None = None


def normalize(name: str) -> str:
    """Whitespace-normalised display name. Case is preserved."""
    return re.sub(r"\s+", " ", (name or "").strip())


def _key(name: str) -> str:
    """Case-insensitive lookup key."""
    return normalize(name).casefold()


def slugify(name: str) -> str:
    """Filesystem-safe slug, stable across runs."""
    s = normalize(name).casefold()
    s = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "_", s)
    return s.strip("_") or "unassigned"


def _read_tsv(path: Path, encoding: str = "utf-8") -> list[dict]:
    with open(path, encoding=encoding, errors="replace", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def _load_crosswalk() -> list[str]:
    rows = _read_tsv(CROSSWALK)
    names = [normalize(r.get("ictv_name", "")) for r in rows]
    return [n for n in names if n]


def _load_nonplant() -> set[str]:
    if not NONPLANT.exists():
        return set()
    return {_key(r.get("ictv_name", "")) for r in _read_tsv(NONPLANT) if r.get("ictv_name")}


def _load_alias_map(canonical: set[str]) -> dict[str, str]:
    """Alias / synonym / abbreviation -> canonical plant species name.

    Sources, in increasing priority (later writes win only when unambiguous):
      species_aliases.tsv        ncbi_names, abbreviations
      virus_directory.json       aliases (strain names included)
      species_crosswalk.tsv      ncbi_names
    A key that maps to two different canonical names is dropped rather than
    guessed at.
    """
    canonical_by_key = {_key(n): n for n in canonical}
    raw: dict[str, set[str]] = {}

    def add(alias: str, target: str) -> None:
        alias = normalize(alias)
        if not alias or not target:
            return
        k = _key(alias)
        if not k or k in canonical_by_key:
            return
        raw.setdefault(k, set()).add(target)

    if ALIASES.exists():
        for r in _read_tsv(ALIASES):
            target = normalize(r.get("ictv_name", ""))
            if target not in canonical:
                continue
            for col in ("ncbi_names", "abbreviations"):
                for part in re.split(r"[;\u3001]", r.get(col, "") or ""):
                    add(part, target)

    if DIRECTORY.exists():
        try:
            payload = json.loads(DIRECTORY.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            payload = {}
        for rec in payload.get("species", []):
            target = normalize(rec.get("name", ""))
            if target not in canonical:
                continue
            for alias in rec.get("aliases", []) or []:
                add(alias, target)

    for r in _read_tsv(CROSSWALK):
        target = normalize(r.get("ictv_name", ""))
        if target not in canonical:
            continue
        for part in re.split(r"[;\u3001]", r.get("ncbi_names", "") or ""):
            add(part, target)

    return {k: next(iter(v)) for k, v in raw.items() if len(v) == 1}


def _taxonomy_from_crosswalk() -> dict[str, dict]:
    out: dict[str, dict] = {}
    if not TAX_CROSSWALK.exists():
        return out
    for r in _read_tsv(TAX_CROSSWALK):
        name = normalize(r.get("Species_ICTV", ""))
        if not name:
            continue
        fam = normalize(r.get("Family", ""))
        gen = normalize(r.get("Genus", ""))
        genome = normalize(r.get("Genome", ""))
        if name not in out or (not out[name]["family"] and fam):
            out[name] = {
                "family": fam,
                "genus": gen,
                "genome": genome,
                "taxonomy_source": "plant_virus_taxonomy_crosswalk",
            }
    return out


def _taxonomy_from_directory() -> dict[str, dict]:
    out: dict[str, dict] = {}
    if not DIRECTORY.exists():
        return out
    try:
        payload = json.loads(DIRECTORY.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return out
    for rec in payload.get("species", []):
        name = normalize(rec.get("name", ""))
        if not name:
            continue
        out[name] = {
            "family": normalize(rec.get("family", "")),
            "genus": normalize(rec.get("genus", "")),
            "genome": normalize(rec.get("genome", "")),
            "taxonomy_source": "virus_directory",
        }
    return out


def _taxonomy_from_ref_info(needed: set[str]) -> dict[str, dict]:
    """Last-resort family/genus lookup for unresolved names.

    Ref.Info has ~211k rows, so this only runs when something is unresolved.
    Species are matched by Species_Canonical / Species_ICTV / VMR_Species.
    """
    out: dict[str, dict] = {}
    if not REF_INFO.exists() or not needed:
        return out
    wanted = {_key(n) for n in needed}
    try:
        with open(REF_INFO, encoding="utf-8-sig", errors="replace", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                fam = normalize(row.get("VMR_Family", ""))
                gen = normalize(row.get("VMR_Genus", ""))
                if not fam and not gen:
                    continue
                for col in ("Species_Canonical", "Species_ICTV", "VMR_Species"):
                    name = normalize(row.get(col, ""))
                    k = _key(name)
                    if name and k in wanted and k not in {_key(x) for x in out}:
                        out[name] = {
                            "family": fam,
                            "genus": gen,
                            "genome": "",
                            "taxonomy_source": "ref_info",
                        }
    except OSError:
        return out
    return out


def load_scope(force: bool = False) -> dict:
    """Load and cache the plant-virus scope.

    Returns a dict with:
      species           {name: {family, genus, genome, taxonomy_source,
                                 taxonomy_missing}}
      families          {family: species_count}  (unresolved excluded)
      genera            {"Family|Genus": species_count}
      missing_taxonomy  [name, ...]
      excluded_nonplant [name, ...]
      counts            {species, families, genera, ...}
    """
    global _CACHE
    if _CACHE is not None and not force:
        return _CACHE

    nonplant_keys = _load_nonplant()
    names = _load_crosswalk()

    seen: set[str] = set()
    excluded: list[str] = []
    ordered: list[str] = []
    for name in names:
        k = _key(name)
        if k in seen:
            continue
        seen.add(k)
        if k in nonplant_keys:
            excluded.append(name)
            continue
        ordered.append(name)

    tax = _taxonomy_from_crosswalk()
    tax.update({k: v for k, v in _taxonomy_from_directory().items() if k not in tax})

    unresolved = [n for n in ordered if not tax.get(n, {}).get("family")]
    if unresolved:
        fallback = _taxonomy_from_ref_info(set(unresolved))
        for name, rec in fallback.items():
            if not tax.get(name, {}).get("family"):
                tax[name] = rec

    species: dict[str, dict] = {}
    families: Counter = Counter()
    genera: Counter = Counter()
    missing: list[str] = []
    for name in ordered:
        rec = tax.get(name, {})
        fam = normalize(rec.get("family", ""))
        if fam.strip().lower() in ("none", "na", "unknown"):
            fam = "Unassigned"
        gen = normalize(rec.get("genus", ""))
        is_missing = not fam
        if is_missing:
            missing.append(name)
        else:
            families[fam] += 1
            if gen:
                genera[f"{fam}|{gen}"] += 1
        species[name] = {
            "name": name,
            "family": fam,
            "genus": gen,
            "genome": normalize(rec.get("genome", "")),
            "taxonomy_source": rec.get("taxonomy_source", ""),
            "taxonomy_missing": is_missing,
        }

    alias_map = _load_alias_map(set(species))

    _CACHE = {
        "species": species,
        "families": dict(families),
        "genera": dict(genera),
        "missing_taxonomy": missing,
        "excluded_nonplant": excluded,
        "aliases": alias_map,
        "counts": {
            "species": len(species),
            "families": len(families),
            "genera": len(genera),
            "taxonomy_missing": len(missing),
            "excluded_nonplant": len(excluded),
            "base_crosswalk": len(names),
            "aliases": len(alias_map),
        },
    }
    return _CACHE


def plant_species() -> set[str]:
    return set(load_scope()["species"])


def plant_families() -> set[str]:
    # The scope builder can emit the literal string "None" for a record with a
    # missing family; it is not a family and must not inflate the count.
    return {
        str(f).strip() for f in load_scope()["families"]
        if f and str(f).strip() not in ("None", "NA", "unknown")
    }


def plant_genera() -> set[tuple[str, str]]:
    out = set()
    for key in load_scope()["genera"]:
        parts = str(key).split("|", 1)
        if len(parts) != 2 or any(p.strip() in ("", "None", "NA", "unknown") for p in parts):
            continue
        out.add((parts[0].strip(), parts[1].strip()))
    return out


def resolve(name: str) -> str:
    """Resolve a canonical name or alias/synonym to a plant-virus species.

    Returns "" when the name is not in scope. Resolution is exact after
    whitespace normalisation and case folding; strain suffixes such as
    ``[CM:AGFG14:2009]`` are stripped when the base name resolves.
    """
    scope = load_scope()
    name = normalize(name)
    if not name:
        return ""
    if name in scope["species"]:
        return name
    k = _key(name)
    aliases = scope["aliases"]
    if k in aliases:
        return aliases[k]
    # `Ageratum yellow vein virus - [Hn17]` / `...(isolate X)` -> base name
    base = re.sub(r"\s*[\[(（].*?[\]）)]\s*$", "", name).strip(" -–—")
    if base and base != name:
        return resolve(base)
    return ""


def family_of(name: str) -> str:
    canonical = resolve(name)
    return load_scope()["species"].get(canonical, {}).get("family", "") if canonical else ""


def genus_of(name: str) -> str:
    canonical = resolve(name)
    return load_scope()["species"].get(canonical, {}).get("genus", "") if canonical else ""


def genome_of(name: str) -> str:
    canonical = resolve(name)
    return load_scope()["species"].get(canonical, {}).get("genome", "") if canonical else ""


def is_plant(name: str) -> bool:
    return bool(resolve(name))


def summary() -> dict:
    scope = load_scope()
    out = dict(scope["counts"])
    out["top_families"] = sorted(scope["families"].items(), key=lambda kv: -kv[1])[:15]
    out["taxonomy_sources"] = dict(
        Counter(v["taxonomy_source"] for v in scope["species"].values())
    )
    return out


def _print_summary() -> None:
    s = summary()
    print(f"plant species      {s['species']}")
    print(f"families           {s['families']}")
    print(f"genera             {s['genera']}")
    print(f"taxonomy missing   {s['taxonomy_missing']}")
    print(f"excluded non-plant {s['excluded_nonplant']}")
    print(f"base crosswalk     {s['base_crosswalk']}")
    print("taxonomy sources   " + json.dumps(s["taxonomy_sources"], ensure_ascii=False))
    print("top families:")
    for fam, n in s["top_families"]:
        print(f"  {n:5d}  {fam}")


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "summary"
    if cmd == "summary":
        if "--json" in argv:
            print(json.dumps(summary(), ensure_ascii=False, indent=2))
        else:
            _print_summary()
    elif cmd == "species":
        for name in sorted(load_scope()["species"]):
            print(name)
    elif cmd == "families":
        for fam, n in sorted(load_scope()["families"].items(), key=lambda kv: (-kv[1], kv[0])):
            print(f"{fam}\t{n}")
    elif cmd == "genera":
        for key, n in sorted(load_scope()["genera"].items(), key=lambda kv: (-kv[1], kv[0])):
            fam, gen = key.split("|", 1)
            print(f"{fam}\t{gen}\t{n}")
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
