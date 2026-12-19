#!/usr/bin/env python3
"""Apply ICTV (VMR MSL41) name authority + plant scope to the disease layer.

Goal
----
``data/site/disease_index.json`` links diseases to virus names *as the source
text wrote them* (literature/DPV/EPPO wording).  That is good for provenance
and bad for aggregation: "Tomato yellow leaf curl virus-Thailand", "TYLCV"
and "Tomato yellow leaf curl virus" are three strings for one species, and a
handful of animal viruses leak in through sentence co-occurrence.

This script adds, per link, the ICTV species the name resolves to (or
``unresolved``), its taxonomy, and a three-way plant scope, so downstream
code can filter without losing the original wording.

Sources (all read-only)
-----------------------
data/site/VMR_MSL41.txt                     ICTV VMR, MSL41 (cp1252, tabs)
src/web/site/phylo/data/MSL41_species.tsv           17,554 species + full lineage + Genome
data/site/plant_virus_taxonomy_crosswalk.tsv  ICTV<->NCBI, In_strict_baseline
data/site/Plant_Virus_Full.Info.tsv          plant-virus record species names
data/site/disease_index.json                 input disease layer

Outputs
-------
data/site/disease_index_scoped.json          same schema + scope fields
src/knowledge/disease_entities/data/disease_scope_audit.tsv  first 300 links, human check

Matching contract (no fuzzy matching, ever)
-------------------------------------------
Exact key lookup only, in this order:
  1. ICTV species (official name)
  2. synonym  (VMR "Virus name(s)", ';' separated, conservative ',' split)
  3. abbreviation (VMR "Virus name abbreviation(s)")
  4. same three after mechanical normalisation: strip quotes, trailing
     [bracket] / (paren) isolate tags, and "-Strain" suffixes.
An alias that points at more than one species is dropped (counted in
``ambiguous_alias_dropped``) rather than guessed.  A name that still misses
stays ``unresolved`` and keeps its raw string; nothing is removed.

Scope contract
--------------
plant    : VMR Host source contains "plants", OR crosswalk
           In_strict_baseline == 1, OR species appears in
           Plant_Virus_Full.Info (Species_ICTV column).
nonplant : no plant evidence, and VMR Host source names an explicit non-plant
           host (vertebrates / invertebrates / fungi / bacteria / archaea /
           protists / algae / other).
unknown  : neither; kept in the output, counted in stats.  Unresolved names
           are always unknown.

Usage
-----
    python src/knowledge/disease_entities/apply_ictv_scope.py
    python src/knowledge/disease_entities/apply_ictv_scope.py --audit-rows 300
"""

from __future__ import annotations

import argparse
import collections
import csv
import datetime as _dt
import difflib
import json
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))

SRC_VMR = os.path.join(ROOT, "data", "site", "VMR_MSL41.txt")
SRC_SPECIES = os.path.join(ROOT, "src/web/site", "phylo", "data", "MSL41_species.tsv")
SRC_CROSSWALK = os.path.join(ROOT, "data", "site", "plant_virus_taxonomy_crosswalk.tsv")
SRC_PVFI = os.path.join(ROOT, "data", "site", "Plant_Virus_Full.Info.tsv")
SRC_INDEX = os.path.join(ROOT, "data", "site", "disease_index.json")

OUT_JSON = os.path.join(ROOT, "data", "site", "disease_index_scoped.json")
OUT_AUDIT = os.path.join(HERE, "data", "disease_scope_audit.tsv")

# VMR "Host source" vocabulary (observed values, '(S)' = suspected source).
PLANT_TOKENS = {"plants"}
NONPLANT_HOST_TOKENS = {
    "vertebrates",
    "invertebrates",
    "fungi",
    "bacteria",
    "archaea",
    "protists",
    "algae",
    "other",
}
# Environmental / metagenomic sources: not a host -> no scope evidence either way.
ENVIRONMENT_TOKENS = {
    "unknown",
    "soil",
    "freshwater",
    "marine",
    "sewage",
    "air",
    "phytobiome",
}

_WS_RE = re.compile(r"\s+")
_BRACKET_TAIL_RE = re.compile(r"\s*\[[^\[\]]*\]\s*$")
_PAREN_TAIL_RE = re.compile(r"\s*\([^()]*\)\s*$")
_PUNCT_TAIL_RE = re.compile(r"[\s,;.:]+$")
_STRAINISH_RE = re.compile(r"^(strain|isolate|clone|variant|complete|partial|segment)\b", re.I)


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------
def norm_key(text: str) -> str:
    """Case/whitespace-insensitive key.  Punctuation inside names is kept."""
    if text is None:
        return ""
    s = str(text).strip().strip("\"'").strip()
    s = s.replace("\u2019", "'").replace("\u2013", "-").replace("\u2014", "-")
    s = _WS_RE.sub(" ", s)
    return s.casefold()


def clean_display(text: str) -> str:
    """Display form: trimmed, outer quotes removed, inner whitespace collapsed."""
    if text is None:
        return ""
    s = str(text).strip().strip("\"'").strip()
    return _WS_RE.sub(" ", s)


def atomic_write_text(path: str, text: str) -> None:
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".tmp-", suffix=".part")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def read_text_any(path: str) -> str:
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="replace")


# --------------------------------------------------------------------------
# loaders
# --------------------------------------------------------------------------
def load_species_table(path: str):
    """MSL41_species.tsv -> {species: {realm, family, genus, genome}}."""
    meta = {}
    with open(path, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            sp = clean_display(row.get("Species", ""))
            if not sp:
                continue
            meta[sp] = {
                "realm": clean_display(row.get("Realm", "")),
                "family": clean_display(row.get("Family", "")),
                "genus": clean_display(row.get("Genus", "")),
                "genome": clean_display(row.get("Genome", "")),
                "host_tokens": set(),
                "host_raw": set(),
            }
    return meta


def split_aliases(field: str):
    """Split a VMR 'Virus name(s)' cell into alias strings.

    ';' is the real separator.  ',' only splits when every part looks like an
    independent name (>= 8 chars, none starting with strain/isolate/...), so
    '"Leptolyngbya phage LPP-2, strain SPI"' stays one name.  The full cell is
    always kept as well.
    """
    cell = clean_display(field)
    if not cell:
        return []
    out = []
    for part in cell.split(";"):
        part = clean_display(part)
        if not part:
            continue
        out.append(part)
        if "," in part:
            subs = [clean_display(x) for x in part.split(",")]
            subs = [x for x in subs if x]
            if (
                len(subs) >= 2
                and all(len(x) >= 8 for x in subs)
                and not any(_STRAINISH_RE.match(x) for x in subs)
            ):
                out.extend(subs)
    # de-dup, keep order
    seen = set()
    uniq = []
    for a in out:
        k = norm_key(a)
        if k and k not in seen:
            seen.add(k)
            uniq.append(a)
    return uniq


def host_tokens(cell: str):
    """Parse a VMR 'Host source' cell -> ({base tokens}, {raw tokens})."""
    bases, raws = set(), set()
    for chunk in clean_display(cell).split(","):
        t = clean_display(chunk)
        if not t:
            continue
        raws.add(t)
        base = re.sub(r"\s*\(S\)\s*$", "", t, flags=re.I).strip().casefold()
        if base:
            bases.add(base)
    return bases, raws


def load_vmr(path: str):
    """Parse VMR_MSL41.txt into per-species metadata and alias maps."""
    text = read_text_any(path)
    lines = text.splitlines()
    header = [h.strip() for h in lines[0].split("\t")]
    col = {}
    for i, name in enumerate(header):
        if name and name not in col:
            col[name] = i

    need = [
        "Realm",
        "Family",
        "Genus",
        "Species",
        "Genome",
        "Host source",
        "Virus name(s)",
        "Virus name abbreviation(s)",
        "Isolate ID",
    ]
    missing = [n for n in need if n not in col]
    if missing:
        raise SystemExit("VMR header missing columns: %s" % missing)

    i_species = col["Species"]
    i_names = col["Virus name(s)"]
    i_abbr = col["Virus name abbreviation(s)"]
    i_host = col["Host source"]
    i_genome = col["Genome"]
    i_family = col["Family"]
    i_genus = col["Genus"]
    i_realm = col["Realm"]
    i_iso = col["Isolate ID"]

    rows = []
    for line in lines[1:]:
        if not line.strip():
            continue
        f = line.split("\t")
        if len(f) <= i_host:
            f = f + [""] * (i_host + 1 - len(f))
        sp = clean_display(f[i_species])
        if not sp:
            continue
        rows.append(
            {
                "isolate_id": clean_display(f[i_iso]),
                "species": sp,
                "realm": clean_display(f[i_realm]),
                "family": clean_display(f[i_family]),
                "genus": clean_display(f[i_genus]),
                "genome": clean_display(f[i_genome]),
                "host": f[i_host],
                "names": f[i_names],
                "abbrev": f[i_abbr],
            }
        )
    return rows


def load_crosswalk(path: str):
    strict = set()
    with open(path, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            sp = clean_display(row.get("Species_ICTV", ""))
            if sp and clean_display(row.get("In_strict_baseline", "")) == "1":
                strict.add(sp)
    return strict


def load_pvfi_species(path: str):
    """Plant_Virus_Full.Info.tsv -> set of normalised Species_ICTV names."""
    keys = set()
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        if not reader.fieldnames or "Species_ICTV" not in reader.fieldnames:
            raise SystemExit("Plant_Virus_Full.Info.tsv has no Species_ICTV column")
        for row in reader:
            k = norm_key(row.get("Species_ICTV", ""))
            if k:
                keys.add(k)
    return keys


# --------------------------------------------------------------------------
# name authority
# --------------------------------------------------------------------------
class NameAuthority:
    def __init__(self):
        self.species = {}            # norm -> official species
        self.synonyms = {}           # norm -> {species}
        self.abbrevs = {}            # norm -> {species}
        self.ambiguous = collections.Counter()  # level -> dropped keys
        self.ambiguous_examples = []

    def add_species(self, sp: str) -> None:
        k = norm_key(sp)
        if not k:
            return
        prev = self.species.get(k)
        if prev is not None and prev != sp:
            # Two official names colliding after case-folding: refuse to guess.
            self.ambiguous["species"] += 1
            self.species.pop(k, None)
            return
        self.species[k] = sp

    def _add_alias(self, table, level, alias, species):
        k = norm_key(alias)
        if not k or len(k) < 2:
            return
        if k in self.species:  # official names win, never overwrite
            return
        table.setdefault(k, set()).add(species)

    def add_synonym(self, alias, species):
        self._add_alias(self.synonyms, "synonym", alias, species)

    def add_abbrev(self, alias, species):
        self._add_alias(self.abbrevs, "abbrev", alias, species)

    def freeze(self):
        """Drop aliases that map to >1 species (never guess).

        Idempotent: called once after the VMR pass and again after the species
        table is merged, so the counters accumulate instead of resetting.
        """
        for table, level in ((self.synonyms, "synonym"), (self.abbrevs, "abbrev")):
            dropped = 0
            for k in list(table):
                bucket = table[k]
                if k in self.species:  # an alias that later became a species
                    del table[k]
                    if bucket != {self.species[k]}:
                        dropped += 1
                        self._note_ambiguous(level, k, bucket)
                    continue
                if len(bucket) > 1:
                    dropped += 1
                    self._note_ambiguous(level, k, bucket)
                    del table[k]
            self.ambiguous[level] += dropped

    def _note_ambiguous(self, level, key, bucket):
        for ex in self.ambiguous_examples:
            if ex["level"] == level and ex["alias"] == key:
                return
        if len(self.ambiguous_examples) < 20:
            self.ambiguous_examples.append(
                {"level": level, "alias": key, "species": sorted(bucket)[:5]}
            )

    # -- lookup ---------------------------------------------------------
    def lookup_exact(self, key: str):
        if not key:
            return None
        sp = self.species.get(key)
        if sp:
            return sp, "species"
        bucket = self.synonyms.get(key)
        if bucket:
            return next(iter(bucket)), "synonym"
        bucket = self.abbrevs.get(key)
        if bucket:
            return next(iter(bucket)), "abbrev"
        return None

    def resolve(self, raw: str):
        """Return (species, match_type, stage, used_key) or None."""
        base = clean_display(raw)
        hit = self.lookup_exact(norm_key(base))
        if hit:
            return hit[0], hit[1], "exact", base
        for variant in name_variants(base):
            hit = self.lookup_exact(norm_key(variant))
            if hit:
                return hit[0], hit[1], "normalized", variant
        return None


def name_variants(name: str):
    """Mechanical normalisations, most conservative first.

    Only used to *retry exact lookup*; a variant must still hit an official
    key exactly, so nothing here can invent a match.
    """
    out = []
    seen = set()

    def push(v):
        v = clean_display(v)
        k = norm_key(v)
        if v and k and k not in seen:
            seen.add(k)
            out.append(v)

    cur = clean_display(name)
    push(_PUNCT_TAIL_RE.sub("", cur))

    # strip trailing [isolate tags] and (parentheticals) repeatedly
    cur2 = cur
    for _ in range(4):
        new = _PUNCT_TAIL_RE.sub("", cur2)
        new = _BRACKET_TAIL_RE.sub("", new)
        new = _PAREN_TAIL_RE.sub("", new)
        new = _PUNCT_TAIL_RE.sub("", new)
        if new == cur2:
            break
        cur2 = new
        push(cur2)

    # strip "-Strain" suffixes: longest prefix first, hyphen only
    base = cur2 or cur
    positions = [m.start() for m in re.finditer(r"\s*-\s*", base)]
    for pos in positions:
        prefix = base[:pos].strip()
        suffix = base[pos:].strip(" -")
        if len(prefix.split()) < 2 or not suffix:
            continue
        push(prefix)

    # strip an accession-style trailing token, e.g.
    #   "Soybean mosaic virus 4469-4/CHN/2004" -> "Soybean mosaic virus"
    # Deliberately narrow: the token must contain a digit AND a '/', so short
    # strain designators that are part of the name itself ("Papaya ringspot
    # virus W", "Watermelon mosaic virus 2") are never stripped.
    toks = (cur2 or cur).split()
    if len(toks) >= 3:
        last = toks[-1]
        if re.search(r"\d", last) and "/" in last and re.fullmatch(r"[A-Za-z0-9._/+-]+", last):
            push(" ".join(toks[:-1]))

    # also the fully cleaned name with brackets removed but hyphen kept
    push(cur2)
    return out


def build_authority(vmr_rows):
    auth = NameAuthority()
    species_meta = {}

    for r in vmr_rows:
        sp = r["species"]
        auth.add_species(sp)
        meta = species_meta.setdefault(
            sp,
            {
                "realm": r["realm"],
                "family": r["family"],
                "genus": r["genus"],
                "genome": r["genome"],
                "host_tokens": set(),
                "host_raw": set(),
                "n_isolates": 0,
            },
        )
        meta["n_isolates"] += 1
        for field, target in (("realm", "realm"), ("family", "family"),
                              ("genus", "genus"), ("genome", "genome")):
            if not meta[target] and r[field]:
                meta[target] = r[field]
        toks, raws = host_tokens(r["host"])
        meta["host_tokens"] |= toks
        meta["host_raw"] |= raws
        for alias in split_aliases(r["names"]):
            if norm_key(alias) != norm_key(sp):
                auth.add_synonym(alias, sp)
        for alias in split_aliases(r["abbrev"]):
            if norm_key(alias) != norm_key(sp):
                auth.add_abbrev(alias, sp)

    auth.freeze()
    return auth, species_meta


def merge_species_table(auth, species_meta, table):
    """Add lineage/Genome from MSL41_species.tsv; it is the canonical list."""
    for sp, row in table.items():
        auth.add_species(sp)
        meta = species_meta.setdefault(
            sp,
            {"realm": "", "family": "", "genus": "", "genome": "",
             "host_tokens": set(), "host_raw": set(), "n_isolates": 0},
        )
        for field in ("realm", "family", "genus", "genome"):
            if not meta[field] and row[field]:
                meta[field] = row[field]
    return species_meta


# --------------------------------------------------------------------------
# scope
# --------------------------------------------------------------------------
def decide_scope(species, meta, strict, pvfi):
    if species is None:
        return "unknown", "unresolved_name"
    m = meta.get(species) or {}
    toks = set(m.get("host_tokens") or ())
    if "plants" in toks:
        return "plant", "ICTV_host:plants"
    if species in strict:
        return "plant", "crosswalk_In_strict_baseline=1"
    if norm_key(species) in pvfi:
        return "plant", "Plant_Virus_Full.Info"
    nonplant = sorted(toks & NONPLANT_HOST_TOKENS)
    if nonplant:
        return "nonplant", "ICTV_host:" + ",".join(nonplant)
    env = sorted(toks & ENVIRONMENT_TOKENS)
    if toks:
        return "unknown", "ICTV_host_no_plant:" + ",".join(sorted(toks))
    if env:
        return "unknown", "ICTV_host_environmental:" + ",".join(env)
    return "unknown", "no_host_source"


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--audit-rows", type=int, default=300,
                    help="rows written to the audit TSV (default 300)")
    ap.add_argument("--out-json", default=OUT_JSON)
    ap.add_argument("--out-audit", default=OUT_AUDIT)
    args = ap.parse_args(argv)

    for p in (SRC_VMR, SRC_SPECIES, SRC_CROSSWALK, SRC_PVFI, SRC_INDEX):
        if not os.path.exists(p):
            raise SystemExit("missing input: %s" % p)

    print("[1/6] reading VMR MSL41 ...", flush=True)
    vmr_rows = load_vmr(SRC_VMR)
    print("      %d isolate rows" % len(vmr_rows), flush=True)

    print("[2/6] building name authority ...", flush=True)
    auth, species_meta = build_authority(vmr_rows)
    species_meta = merge_species_table(
        auth, species_meta, load_species_table(SRC_SPECIES)
    )
    auth.freeze()  # re-freeze after species table merge
    print(
        "      species=%d synonym_keys=%d abbrev_keys=%d "
        "ambiguous_dropped(syn=%d,abbr=%d,species=%d)"
        % (len(auth.species), len(auth.synonyms), len(auth.abbrevs),
           auth.ambiguous.get("synonym", 0), auth.ambiguous.get("abbrev", 0),
           auth.ambiguous.get("species", 0)),
        flush=True,
    )

    strict = load_crosswalk(SRC_CROSSWALK)
    pvfi = load_pvfi_species(SRC_PVFI)
    print("      crosswalk strict=%d  PVFI species=%d" % (len(strict), len(pvfi)),
          flush=True)

    print("[3/6] reading disease index ...", flush=True)
    with open(SRC_INDEX, encoding="utf-8") as fh:
        index = json.load(fh)
    diseases = index["diseases"]

    # name cache: the corpus has 777 distinct spellings / 10,830 links
    cache = {}
    unresolved_counts = collections.Counter()

    print("[4/6] resolving links + scope ...", flush=True)
    by_match = collections.Counter()
    scope_counts = collections.Counter()
    by_family = collections.Counter()
    resolved_species = set()
    unresolved_names = set()
    links_before = links_after = 0

    for dis in diseases:
        n_plant = n_nonplant = n_unknown = 0
        for link in dis.get("viruses", []):
            links_before += 1
            raw = clean_display(link.get("virus", ""))
            key = norm_key(raw)
            if key not in cache:
                hit = auth.resolve(raw)
                if hit:
                    sp, mtype, stage, used = hit
                    scope, basis = decide_scope(sp, species_meta, strict, pvfi)
                    cache[key] = (sp, mtype, stage, scope, basis)
                else:
                    cache[key] = (None, "unresolved", "exact", "unknown",
                                  "unresolved_name")
                    unresolved_names.add(raw)
            sp, mtype, stage, scope, basis = cache[key]
            if mtype == "unresolved":
                unresolved_counts[raw] += 1

            link["ictv_species"] = sp
            m = species_meta.get(sp) if sp else None
            link["family"] = (m or {}).get("family") or None
            link["genus"] = (m or {}).get("genus") or None
            link["realm"] = (m or {}).get("realm") or None
            link["genome"] = (m or {}).get("genome") or None
            link["name_match"] = mtype
            link["name_match_stage"] = stage
            link["virus_scope"] = scope
            link["scope_basis"] = basis
            hosts = sorted((m or {}).get("host_raw") or ())
            link["ictv_host_source"] = "; ".join(hosts) if hosts else None

            links_after += 1
            by_match[mtype] += 1
            scope_counts[scope] += 1
            if scope == "plant":
                n_plant += 1
            elif scope == "nonplant":
                n_nonplant += 1
            else:
                n_unknown += 1
            if sp:
                resolved_species.add(sp)
                fam = (m or {}).get("family") or "(unassigned)"
                by_family[fam] += 1

        dis["n_plant"] = n_plant
        dis["n_nonplant"] = n_nonplant
        dis["n_unknown"] = n_unknown
        dis["all_nonplant"] = bool(n_nonplant > 0 and n_plant == 0)

    print("[5/6] writing outputs ...", flush=True)

    diseases_with_plant = sum(1 for d in diseases if d.get("n_plant", 0) > 0)
    all_nonplant = [d for d in diseases if d.get("all_nonplant")]

    nonplant_examples = []
    for d in all_nonplant:
        for link in d.get("viruses", []):
            if link.get("virus_scope") == "nonplant":
                nonplant_examples.append(
                    {
                        "disease_id": d.get("disease_id"),
                        "disease": d.get("name"),
                        "virus_raw": link.get("virus"),
                        "ictv_species": link.get("ictv_species"),
                        "family": link.get("family"),
                        "scope_basis": link.get("scope_basis"),
                    }
                )
                if len(nonplant_examples) >= 20:
                    break
        if len(nonplant_examples) >= 20:
            break

    n_links = max(links_after, 1)
    stats = {
        "diseases": len(diseases),
        "links_before": links_before,
        "links_after": links_after,
        "plant_links": scope_counts.get("plant", 0),
        "nonplant_links": scope_counts.get("nonplant", 0),
        "unknown_links": scope_counts.get("unknown", 0),
        "diseases_with_plant_link": diseases_with_plant,
        "diseases_all_nonplant": len(all_nonplant),
        "resolved_species": len(resolved_species),
        "unresolved_names": len(unresolved_names),
        "ambiguous_alias_dropped": int(
            auth.ambiguous.get("synonym", 0)
            + auth.ambiguous.get("abbrev", 0)
            + auth.ambiguous.get("species", 0)
        ),
        "by_match": {k: by_match[k] for k in
                     ("species", "synonym", "abbrev", "unresolved")},
        "by_family_top20": [[f, c] for f, c in by_family.most_common(20)],
        "plant_link_pct": round(100.0 * scope_counts.get("plant", 0) / n_links, 2),
        "unresolved_pct": round(100.0 * by_match.get("unresolved", 0) / n_links, 2),
        "nonplant_examples": nonplant_examples,
    }

    out = {
        "generated": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sources": index.get("sources") or [],
        "provenance": {
            "name_authority": "ICTV VMR MSL41 (VMR_MSL41.txt)",
            "lineage_genome": "src/web/site/phylo/data/MSL41_species.tsv",
            "plant_evidence": [
                "VMR Host source",
                "plant_virus_taxonomy_crosswalk.tsv In_strict_baseline",
                "Plant_Virus_Full.Info.tsv Species_ICTV",
            ],
            "input_index": "data/site/disease_index.json",
            "note": "no link removed; filter on virus_scope downstream",
            "ambiguous_alias_examples": auth.ambiguous_examples,
        },
        "index_stats": index.get("stats") or {},
        "stats": stats,
        "diseases": diseases,
    }
    atomic_write_text(
        args.out_json,
        json.dumps(out, ensure_ascii=False, indent=1) + "\n",
    )

    # audit TSV
    header = ["disease", "virus_raw", "ictv_species", "name_match",
              "virus_scope", "scope_basis", "source", "doi", "snippet"]
    lines = ["\t".join(header)]
    written = 0
    for dis in diseases:
        if written >= args.audit_rows:
            break
        for link in dis.get("viruses", []):
            if written >= args.audit_rows:
                break
            snippet = clean_display(link.get("snippet", "") or "")[:200]
            snippet = snippet.replace("\t", " ").replace("\n", " ").replace("\r", " ")
            row = [
                str(dis.get("name", "")),
                str(link.get("virus", "")),
                str(link.get("ictv_species") or ""),
                str(link.get("name_match", "")),
                str(link.get("virus_scope", "")),
                str(link.get("scope_basis", "")),
                str(link.get("source", "")),
                str(link.get("doi", "") or ""),
                snippet,
            ]
            lines.append("\t".join(x.replace("\t", " ") for x in row))
            written += 1
    atomic_write_text(args.out_audit, "\n".join(lines) + "\n")

    print("[6/6] stats ...", flush=True)
    print(json.dumps(stats, ensure_ascii=False, indent=2))

    # unresolved reason mix (always printed; cheap and useful)
    reason_counts = collections.Counter()
    for raw, n in unresolved_counts.items():
        reason_counts[classify_unresolved(raw)] += n
    print("\n=== unresolved reasons (by links) ===")
    for reason, n in reason_counts.most_common():
        print("  %-5d %5.1f%%  %s" % (n, 100.0 * n / n_links, reason))

    # scope-branch self check on real VMR species (NOT part of the disease
    # data): proves the nonplant branch fires when a host source says so.
    probe_raw = "Human betaherpesvirus 5"
    probe = auth.resolve(probe_raw)
    if probe:
        p_sp, p_mt, p_stage, _ = probe
        p_scope, p_basis = decide_scope(p_sp, species_meta, strict, pvfi)
        print("\n=== nonplant branch self-check (real VMR species, not in corpus) ===")
        print("  %s -> %s (%s, %s) | host=%s -> %s (%s)"
              % (probe_raw, p_sp, p_mt, p_stage,
                 "; ".join(sorted(species_meta[p_sp]["host_raw"])),
                 p_scope, p_basis))

    unresolved_ratio = by_match.get("unresolved", 0) / n_links
    if unresolved_ratio > 0.30:
        print("\n=== unresolved > 30%% (%.1f%%): 20 sampled names ===" %
              (100 * unresolved_ratio))
        sample = [n for n, _ in unresolved_counts.most_common(20)]
        candidates = sorted(set(auth.species.values())) + sorted(auth.synonyms)
        for raw in sample:
            close = difflib.get_close_matches(raw, candidates, n=1, cutoff=0.0)
            best = close[0] if close else ""
            ratio = (difflib.SequenceMatcher(
                None, raw.casefold(), best.casefold()).ratio() if best else 0.0)
            reason = classify_unresolved(raw)
            print("  %-55s links=%-4d closest=%-45s sim=%.2f  %s"
                  % (raw[:55], unresolved_counts[raw], best[:45], ratio, reason))

    print("\nwrote %s (%.1f MB)" % (args.out_json,
                                    os.path.getsize(args.out_json) / 1e6))
    print("wrote %s (%d rows)" % (args.out_audit, written))
    return 0


def classify_unresolved(raw: str) -> str:
    s = raw.strip()
    low = s.casefold()
    if re.search(r"\[[^\]]*\]", s):
        return "isolate tag not in ICTV"
    if re.search(r"\b(virus|viroid|satellite)\s+[A-Z0-9]{1,4}\b", s) and len(s.split()) <= 3:
        return "letter-coded name (likely synonym variant)"
    if low.endswith("spp.") or " sp." in low:
        return "genus/species-group wording"
    if re.search(r"\b(isolate|strain|variant|pathotype|isolate)\b", low):
        return "strain wording"
    if len(s.split()) >= 4 and low.endswith("virus"):
        return "vernacular name absent from VMR (not a species)"
    if low.endswith("virus") or low.endswith("viroid"):
        return "virus-like string not in VMR (vernacular or obsolete)"
    return "not a virus name / free-text phrase"


if __name__ == "__main__":
    sys.exit(main())
