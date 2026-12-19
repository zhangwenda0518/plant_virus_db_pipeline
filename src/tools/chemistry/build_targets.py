# -*- coding: utf-8 -*-
"""Build the PVDB-T target entity table (target layer).

Absorbs the PVDCDB "target layer" idea and materialises it from the structure
inventory this platform already holds.  Purely local: no network access, no
mutation of the 14/15 source data.

Inputs (read-only)
    src/tools/uniprot_structures/webapp/data/proteins.json
        list of records: a=UniProt accession, e=entry name, o=virus species,
        L=length, s=structure sources, p=";"-separated PDB ids, af=AlphaFold
        model file, sf=self-fold cif file, bf=BFVD cluster representative,
        rv=RVPSD model file (empty when no RVPSD model is attached).
    src/tools/rvpsd_structures/webapp/data/structures_index.json
        {count_species, count_proteins, species:[{name, family, abbrev,
        proteins:[{acc, fas, product, plen, src, url, ...}]}]}
    src/tools/uniprot_structures/webapp/data/stats.json
        reference field glossary / denominators only.

Outputs
    src/tools/chemistry/data/target_index.json     full document (indent=1)
    data/site/target_index.json             published copy (compact)
    src/tools/chemistry/data/target_index.tsv      audit view

ID scheme
    PVDB-T + 5 digits.  The UniProt block is sorted by UniProt accession and
    numbered first; the RVPSD-only block follows, sorted by (virus, acc).
    Same inputs -> same ids.

protein_kind mapping (entry-name prefix, before the first "_")
    coat protein : CAPSD, CAPSID, COAT, NCAP, MCAPS, CP
                   (capsid/nucleocapsid synonyms are folded into coat protein)
    polymerase   : RDRP*, POL*            (RDRP, POLG, POL1/2/N, ...)
    movement     : MOV*, MP*, MVP*        (MP, MP1, MVP, ...)
    protease     : PRO*, NIA*             (PRO, NIa, ...)
    helicase     : HEL*
    HSP          : HSP*
    TGB          : TGB*                   (TGB1/2/3)
    other        : everything else        (REP, VSR, P19, AC4, ...)
    Checked in that order, first match wins.  RVPSD-only targets are classified
    from the `product` string with the equivalent keyword table (see
    protein_kind_rules in the output document).

RVPSD alignment (conservative; no forced matches)
    1. rv_filename    : proteins.json `rv` filename (minus ".pdb") equals an
                        RVPSD `fas` value -> that row's `acc`.
    2. accession      : UniProt accession equals an RVPSD `acc` exactly
                        (AFDB/SELF/PDB rows in the RVPSD index are keyed by
                        UniProt accession).
    3. species_length : the UniProt organism maps to an RVPSD species (base
                        name after stripping parenthetical isolate/strain/
                        abbreviation groups, or an abbreviation token such as
                        "TuMV"), the two base names share at least two
                        meaningful tokens (guards against ambiguous
                        abbreviations such as BYDV), and exactly one RVPSD
                        protein of that species is the unique closest by
                        length within min(max(5, 3% of L), 100) aa.  Ties are
                        skipped.
    Every RVPSD accession claimed by any UniProt target is marked consumed;
    the remaining accessions become source=RVPSD targets with uniprot=null.
"""
from __future__ import annotations

import csv
import json
import os
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
UNIPROT_PATH = os.path.join(
    ROOT, "src/tools/uniprot_structures", "webapp", "data", "proteins.json"
)
RVPSD_PATH = os.path.join(
    ROOT, "src/tools/rvpsd_structures", "webapp", "data", "structures_index.json"
)
OUT_DIR = os.path.join(ROOT, "src/tools/chemistry", "data")
OUT_PATH = os.path.join(OUT_DIR, "target_index.json")
PUB_PATH = os.path.join(ROOT, "data", "site", "target_index.json")
TSV_PATH = os.path.join(OUT_DIR, "target_index.tsv")

SRC_ORDER = ("PDB", "AFDB", "BFVD", "RVPSD", "SELF")
KINDS = (
    "polymerase",
    "coat protein",
    "movement",
    "protease",
    "helicase",
    "HSP",
    "TGB",
    "other",
)
KIND_ORDER = {k: i for i, k in enumerate(KINDS)}

ENTRY_KIND_RULES = (
    ("coat protein", ("CAPSD", "CAPSID", "COAT", "NCAP", "MCAPS", "CP")),
    ("polymerase", ("RDRP", "POL")),
    ("movement", ("MOV", "MP", "MVP")),
    ("protease", ("PRO", "NIA")),
    ("helicase", ("HEL",)),
    ("HSP", ("HSP",)),
    ("TGB", ("TGB",)),
)

PRODUCT_KIND_RULES = (
    ("TGB", ("triple gene block",)),
    ("coat protein", ("coat protein", "capsid protein", "capsid", "nucleocapsid")),
    ("polymerase", ("rna-dependent rna polymerase", "replicase", "rdrp", "polymerase")),
    ("movement", ("movement protein", "movement")),
    ("protease", ("protease", "proteinase")),
    ("helicase", ("helicase",)),
    ("HSP", ("heat shock", "hsp")),
)

PAREN_RE = re.compile(r"\s*\(([^()]*)\)")
ABBR_RE = re.compile(r"^[A-Za-z][A-Za-z0-9\-]{1,14}$")
NON_ABBR_PREFIXES = (
    "isolate",
    "strain",
    "serotype",
    "variant",
    "subsp",
    "cultivar",
    "pathovar",
)
# Abbreviations are not unique across the literature (BYDV is used for both
# Barley/Cereal yellow dwarf and Bean yellow disorder).  An abbreviation-only
# species link is therefore accepted only when the two base names share at
# least two meaningful tokens (or one name contains the other).
STOP_TOKENS = {
    "virus",
    "viruses",
    "isolate",
    "strain",
    "satellite",
    "associated",
    "and",
    "of",
    "the",
    "a",
    "an",
    "sp",
    "spp",
}

# species+length alignment tolerance
LEN_TOL_PCT = 0.03
LEN_TOL_MIN = 5
LEN_TOL_MAX = 100


def _load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _write_json(path, obj, compact):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        if compact:
            json.dump(obj, fh, ensure_ascii=False, separators=(",", ":"))
        else:
            json.dump(obj, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    os.replace(tmp, path)


def _write_tsv(path, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, delimiter="\t", lineterminator="\n")
        writer.writerow(
            [
                "target_id",
                "uniprot",
                "entry_name",
                "protein_kind",
                "virus",
                "length",
                "sources",
                "n_pdb",
            ]
        )
        for r in rows:
            writer.writerow(
                [
                    r["target_id"],
                    r["uniprot"] or "",
                    r["entry_name"] or "",
                    r["protein_kind"],
                    r["virus"] or "",
                    r["length"] if r["length"] is not None else "",
                    ",".join(r["structure_sources"]),
                    len(r["pdb_ids"]),
                ]
            )
    os.replace(tmp, path)


# ---------------------------------------------------------------- taxonomy --

def strip_parens(name):
    """Drop nested parenthetical groups (isolate/strain/abbreviation)."""
    prev = None
    cur = name or ""
    while prev != cur:
        prev = cur
        cur = PAREN_RE.sub("", cur)
    return re.sub(r"\s+", " ", cur).strip().lower().rstrip(".")


def paren_tokens(name):
    return [m.group(1) for m in PAREN_RE.finditer(name or "")]


def abbrev_keys(token):
    token = (token or "").strip().replace(" ", "")
    if not ABBR_RE.match(token):
        return set()
    low = token.lower()
    if low.startswith(NON_ABBR_PREFIXES):
        return set()
    upper = token.upper()
    return {
        ("abbr", upper),
        ("abbr", upper.split("-")[0]),
        ("abbr", upper.replace("-", "")),
    }


def organism_keys(name):
    keys = set()
    base = strip_parens(name)
    if base:
        keys.add(("name", base))
    for token in paren_tokens(name):
        keys |= abbrev_keys(token)
    return keys


def species_keys(name, abbrev):
    keys = set()
    base = strip_parens(name)
    if base:
        keys.add(("name", base))
    for token in [abbrev or ""] + paren_tokens(name):
        keys |= abbrev_keys(token)
    return keys


def _name_tokens(base):
    return {
        t
        for t in re.split(r"[^a-z0-9]+", base.lower())
        if t and t not in STOP_TOKENS
    }


def species_compatible(organism, species_name):
    """Guard against abbreviation collisions across different viruses."""
    a = strip_parens(organism)
    b = strip_parens(species_name)
    if not a or not b:
        return False
    if a == b or a in b or b in a:
        return True
    return len(_name_tokens(a) & _name_tokens(b)) >= 2


# --------------------------------------------------------------- structure --

def rvpsd_base_length(record):
    """Best-effort full-protein length for one RVPSD model row."""
    try:
        plen = record.get("plen")
        if plen:
            return int(plen)
    except (TypeError, ValueError):
        pass
    fas = record.get("fas") or ""
    if "_CDD_" in fas:
        tail = fas.split("_CDD_", 1)[0].rsplit("_", 1)[-1]
        return int(tail) if tail.isdigit() else None
    if fas.startswith("u_") or fas.endswith("_self"):
        return None
    tail = fas.rsplit("_", 1)[-1]
    if tail.isdigit():
        value = int(tail)
        return value if 20 <= value <= 12000 else None
    return None


def unit_length(unit):
    """Dominant (then largest) parsed length across one protein's models."""
    if not unit["lengths"]:
        return None
    value, _ = max(unit["lengths"].items(), key=lambda kv: (kv[1], kv[0]))
    return value


def kind_from_entry(entry):
    prefix = (entry or "").split("_", 1)[0].upper()
    for kind, stems in ENTRY_KIND_RULES:
        if any(prefix.startswith(stem) for stem in stems):
            return kind
    return "other"


def kind_from_product(product):
    text = (product or "").lower()
    if re.search(r"\bnia\b", text):
        return "protease"
    for kind, needles in PRODUCT_KIND_RULES:
        if any(n in text for n in needles):
            return kind
    return "other"


def order_sources(sources):
    present = set(sources or [])
    ordered = [s for s in SRC_ORDER if s in present]
    ordered.extend(sorted(present - set(SRC_ORDER)))
    return ordered


def alpha_id(value):
    if not value:
        return None
    name = str(value).rsplit("/", 1)[-1]
    for suffix in ("_model.cif", "_model.pdb", ".cif", ".pdb"):
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return name


def pdb_ids(value):
    seen = []
    for token in (value or "").split(";"):
        token = token.strip().upper()
        if token and token not in seen:
            seen.append(token)
    return seen


# ------------------------------------------------------------------ main ----

def main():
    proteins = _load_json(UNIPROT_PATH)
    rvpsd = _load_json(RVPSD_PATH)
    species = rvpsd.get("species") or []

    # ---- RVPSD inventory -------------------------------------------------
    units = {}
    fas_to_acc = {}
    species_accs = []
    key_index = defaultdict(set)
    rvpsd_rows = 0

    for idx, sp in enumerate(species):
        accs = set()
        for rec in sp.get("proteins") or []:
            rvpsd_rows += 1
            acc = rec.get("acc")
            if not acc:
                continue
            accs.add(acc)
            fas = rec.get("fas")
            if fas:
                fas_to_acc.setdefault(fas, acc)
            unit = units.get(acc)
            if unit is None:
                unit = units[acc] = {
                    "lengths": Counter(),
                    "species": set(),
                    "kinds": Counter(),
                    "models": 0,
                    "methods": set(),
                    "self_file": None,
                }
            unit["models"] += 1
            unit["species"].add(sp.get("name") or "")
            length = rvpsd_base_length(rec)
            if length:
                unit["lengths"][length] += 1
            unit["kinds"][kind_from_product(rec.get("product"))] += 1
            src = rec.get("src")
            if src:
                unit["methods"].add(src)
            if src == "SELF" and rec.get("url"):
                unit["self_file"] = rec["url"].rsplit("/", 1)[-1]
        species_accs.append(accs)
        for key in species_keys(sp.get("name") or "", sp.get("abbrev") or ""):
            key_index[key].add(idx)

    # ---- UniProt targets -------------------------------------------------
    linked_consumed = set()
    uniprot_rows = []
    method_counts = Counter()

    for rec in proteins:
        uniprot = rec.get("a")
        entry = rec.get("e")
        organism = rec.get("o") or ""
        try:
            length = int(rec.get("L"))
        except (TypeError, ValueError):
            length = None

        match_acc = None
        match_by = None

        rv = rec.get("rv") or ""
        if rv:
            key = rv[:-4] if rv.lower().endswith(".pdb") else rv
            match_acc = fas_to_acc.get(key)
            if match_acc:
                match_by = "rv_filename"
        if not match_acc and uniprot in units:
            match_acc, match_by = uniprot, "accession"
        if not match_acc and length:
            candidate = _match_by_species_length(
                organism, length, key_index, species_accs, units, species
            )
            if candidate:
                match_acc, match_by = candidate, "species_length"

        if match_acc:
            method_counts[match_by] += 1
            linked_consumed.add(match_acc)

        sources = order_sources(list(rec.get("s") or []))
        if match_acc and "RVPSD" not in sources:
            sources = order_sources(sources + ["RVPSD"])

        row = {
            "target_id": None,
            "uniprot": uniprot,
            "entry_name": entry,
            "protein_kind": kind_from_entry(entry),
            "virus": organism or None,
            "length": length,
            "structure_sources": sources,
            "pdb_ids": pdb_ids(rec.get("p")),
            "alphafold_id": alpha_id(rec.get("af")),
            "selffold_file": rec.get("sf") or None,
            "source": "UNIPROT",
            "rvpsd_acc": match_acc,
            "rvpsd_match": match_by,
            "rvpsd_models": units[match_acc]["models"] if match_acc else 0,
        }
        if match_acc:
            row["rvpsd_methods"] = sorted(units[match_acc]["methods"])
        uniprot_rows.append(row)

    # ---- RVPSD-only targets ---------------------------------------------
    rvpsd_rows_out = []
    for acc, unit in units.items():
        if acc in linked_consumed:
            continue
        virus = "; ".join(sorted(s for s in unit["species"] if s))
        kind = max(unit["kinds"].items(), key=lambda kv: (kv[1], -KIND_ORDER[kv[0]]))[0]
        rvpsd_rows_out.append(
            {
                "target_id": None,
                "uniprot": None,
                "entry_name": None,
                "protein_kind": kind,
                "virus": virus or None,
                "length": unit_length(unit),
                "structure_sources": ["RVPSD"],
                "pdb_ids": [],
                "alphafold_id": None,
                "selffold_file": unit["self_file"],
                "source": "RVPSD",
                "rvpsd_acc": acc,
                "rvpsd_match": None,
                "rvpsd_models": unit["models"],
                "rvpsd_methods": sorted(unit["methods"]),
            }
        )

    # ---- stable ids ------------------------------------------------------
    uniprot_rows.sort(key=lambda r: r["uniprot"] or "")
    rvpsd_rows_out.sort(key=lambda r: ((r["virus"] or "").lower(), r["rvpsd_acc"]))
    all_rows = uniprot_rows + rvpsd_rows_out
    for i, row in enumerate(all_rows, 1):
        row["target_id"] = "PVDB-T%05d" % i

    # ---- stats ----------------------------------------------------------
    stats = {
        "total": len(all_rows),
        "uniprot_targets": len(uniprot_rows),
        "rvpsd_only_targets": len(rvpsd_rows_out),
        "by_kind": {k: sum(1 for r in all_rows if r["protein_kind"] == k) for k in KINDS},
        "by_source": {
            s: sum(1 for r in all_rows if s in r["structure_sources"]) for s in SRC_ORDER
        },
        "with_structure": sum(1 for r in all_rows if r["structure_sources"]),
        "with_pdb": sum(1 for r in all_rows if r["pdb_ids"]),
        "with_alphafold": sum(1 for r in all_rows if r["alphafold_id"]),
        "with_selffold": sum(1 for r in all_rows if r["selffold_file"]),
        "viruses": len({r["virus"] for r in all_rows if r["virus"]}),
    }

    alignment = {
        "rvpsd_model_rows": rvpsd_rows,
        "rvpsd_proteins": len(units),
        "linked_by_rv_filename": method_counts.get("rv_filename", 0),
        "linked_by_accession": method_counts.get("accession", 0),
        "linked_by_species_length": method_counts.get("species_length", 0),
        "uniprot_with_rvpsd": sum(1 for r in uniprot_rows if r["rvpsd_acc"]),
        "rvpsd_declared_without_current_model": sum(
            1
            for r in uniprot_rows
            if "RVPSD" in r["structure_sources"] and not r["rvpsd_acc"]
        ),
        "rvpsd_accs_consumed": len(linked_consumed),
        "rvpsd_only_proteins": len(rvpsd_rows_out),
        "length_tolerance": (
            "unique closest RVPSD protein within one species-matched virus, "
            "|dL| <= min(max(5, 3% of L), 100) aa; ties skipped; "
            "abbreviation links require >=2 shared name tokens"
        ),
    }

    out = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sources": {
            "uniprot_proteins": (
                "src/tools/uniprot_structures/webapp/data/proteins.json "
                "(a=UniProt acc, e=entry name, o=virus, L=length, s=sources, "
                "p=PDB ids, af=AlphaFold model, sf=self-fold cif, "
                "bf=BFVD cluster rep, rv=RVPSD model file); alphafold_id is "
                "the af basename with '_model.cif' stripped"
            ),
            "rvpsd_index": (
                "src/tools/rvpsd_structures/webapp/data/structures_index.json "
                "(species[].proteins[]: acc, fas, product, plen, src, url)"
            ),
        },
        "id_scheme": (
            "PVDB-T + 5 digits; UniProt block sorted by UniProt accession, "
            "then RVPSD-only block sorted by (virus, acc); stable while inputs "
            "are unchanged"
        ),
        "protein_kind_rules": {
            "entry_name_prefixes": {
                kind: list(stems) for kind, stems in ENTRY_KIND_RULES
            },
            "rvpsd_product_keywords": {
                kind: list(needles) for kind, needles in PRODUCT_KIND_RULES
            },
            "note": (
                "entry prefixes are matched in the order listed, first match "
                "wins; unmatched prefixes and RVPSD products -> other"
            ),
        },
        "alignment": alignment,
        "stats": stats,
        "targets": all_rows,
    }

    _write_json(OUT_PATH, out, compact=False)
    _write_json(PUB_PATH, out, compact=True)
    _write_tsv(TSV_PATH, all_rows)

    print(json.dumps(stats, ensure_ascii=False, indent=1))
    print(json.dumps(alignment, ensure_ascii=False, indent=1))
    print(
        "acceptance: %d targets with a structure source (>=200 required)"
        % stats["with_structure"]
    )
    return 0 if stats["with_structure"] >= 200 else 1


def _match_by_species_length(organism, length, key_index, species_accs, units, species):
    species_idx = set()
    for key in organism_keys(organism):
        species_idx |= key_index.get(key, set())
    species_idx = {
        idx
        for idx in species_idx
        if species_compatible(organism, species[idx].get("name") or "")
    }
    if not species_idx:
        return None

    tolerance = min(max(LEN_TOL_MIN, round(LEN_TOL_PCT * length)), LEN_TOL_MAX)
    best = {}  # acc -> smallest |dL|
    for idx in species_idx:
        for acc in species_accs[idx]:
            lengths = units[acc]["lengths"]
            if not lengths:
                continue
            delta = min(abs(candidate_len - length) for candidate_len in lengths)
            if delta <= tolerance and delta < best.get(acc, 10 ** 9):
                best[acc] = delta
    if not best:
        return None

    ranked = sorted((delta, acc) for acc, delta in best.items())
    if len(ranked) == 1 or ranked[0][0] < ranked[1][0]:
        return ranked[0][1]
    return None  # ambiguous tie -> do not force a match


if __name__ == "__main__":
    raise SystemExit(main())
