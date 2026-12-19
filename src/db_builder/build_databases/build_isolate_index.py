#!/usr/bin/env python3
"""Build the isolate entity layer (PVDB-I) from the frozen full-record table.

An isolate entity is a (species, designation) pair backed by at least two
GenBank accessions. Designations are taken from the structured Isolate/Strain
columns when the snapshot carries them, and from GenBank_Title otherwise.

Writes:
  data/site/isolate_index.tsv        one row per entity (active + review)
  data/site/isolate_accessions.tsv   one row per member accession
  data/site/isolate_registry.json    append-only id registry (never drops an id)
  data/site/isolate_meta.json        build statistics

Read-only with respect to every other input. Safe to re-run: ids are content
hashes, so a rebuild leaves existing ids unchanged.

Usage:
  python src/db_builder/build_databases/build_isolate_index.py
  python src/db_builder/build_databases/build_isolate_index.py --dry-run
  python src/db_builder/build_databases/build_isolate_index.py \\
      --qualifiers data/site/isolate_qualifiers.tsv

--qualifiers prefers GenBank /isolate and /strain (fetched by
scripts/fetch_isolate_qualifiers.py) over title parsing.  Switching sources
re-groups entities and therefore mints new ids; the registry keeps the old ones
as retired, so enable it deliberately and bump the layer version when you do.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
DEFAULT_INFO = ROOT / "data" / "site" / "Plant_Virus_Full.Info.tsv"
DEFAULT_OUT = ROOT / "data" / "site"
ID_PREFIX = "PVDB-I"

# ---------------------------------------------------------------------------
# designation rules
# ---------------------------------------------------------------------------

KW_RE = re.compile(r"\b(?:isolate|strain|variant|pathotype)\s+", re.I)
PV_RE = re.compile(r"\bPV[-\s]?(\d{3,4})\b", re.I)

CONT_STOP = {
    "gene", "genes", "complete", "partial", "segment", "segments", "rna", "dna",
    "mrna", "cds", "coat", "protein", "polyprotein", "genome", "sequence",
    "sequences", "and", "or", "the", "from", "intergenic", "region", "replication",
    "movement", "capsid", "readthrough", "polymerase", "replicase", "satellite",
    "component", "clone", "clones", "orf", "open", "reading", "frame", "putative",
    "hypothetical", "entire", "full", "length", "untranslated", "utr", "promoter",
    "terminator", "associated", "encoding", "encodes", "with", "for", "in", "of",
    "isolate", "strain", "variant", "pathotype", "isolates", "sample",
}

STOP_TOKENS = {
    "plant", "plants", "isolate", "isolates", "strain", "strains", "virus", "viruses",
    "sample", "samples", "field", "host", "unknown", "infected", "positive", "the",
    "and", "from", "with", "sp", "spp", "spp.", "ncbi", "genbank", "complete",
    "genome", "sequence", "partial", "cds", "segment", "rna", "dna", "mrna",
}

DESCRIPTOR_WORDS = {
    "recombinant", "rec", "recomb", "isolate", "wild", "type", "mutant", "clone",
    "variant", "sample", "field", "natural", "infected", "symptomatic",
    "asymptomatic", "unknown", "unnamed", "original", "reference", "vaccine",
    "attenuated", "mild", "severe", "isolate1", "isolate2", "isolate3",
    "isolate4", "isolate5", "isolates", "consensus", "representative", "local",
}

AUTHORITY_RE = re.compile(
    r"^(dsmz|nppo|atcc|evag|inra|cirad|usda|q-?bank|icrisat|ipgr[is]?)(?:[-_\s].*)?$",
    re.I,
)
AUTHORITY_TOKENS = {"dsmz", "nppo", "atcc", "evag", "inra", "cirad", "usda"}

# Sample labels: a container plus a number, carrying no isolate identity.
SAMPLE_LABEL_RE = re.compile(
    r"^(?:plant|sample|tree|leaf|leaves|fruit|seed|seedling|root|stem|flower|"
    r"field|host|isolate|accession|clone)[-_]?\d{1,3}$",
    re.I,
)

COUNTRY_ADJECTIVES = {
    "brazilian", "chinese", "iranian", "japanese", "korean", "indian", "turkish",
    "italian", "spanish", "french", "german", "mexican", "argentine", "argentinian",
    "australian", "canadian", "egyptian", "israeli", "pakistani", "thai",
    "vietnamese", "indonesian", "malaysian", "filipino", "nigerian", "kenyan",
    "ethiopian", "ugandan", "tanzanian", "southafrican", "american", "british",
    "english", "dutch", "belgian", "polish", "russian", "ukrainian", "taiwanese",
    "nepalese", "bangladeshi", "srilankan", "syrian", "jordanian", "lebanese",
    "saudi", "emirati", "moroccan", "algerian", "tunisian", "libyan", "sudanese",
    "colombian", "peruvian", "chilean", "venezuelan", "ecuadorian", "bolivian",
    "paraguayan", "uruguayan", "cuban", "dominican", "guatemalan", "honduran",
    "costa", "rican", "panamanian", "nicaraguan", "salvadoran",
}

ISO2 = """
ad ae af ag ai al am ao aq ar as at au aw ax az ba bb bd be bf bg bh bi bj bl bm
bn bo bq br bs bt bv bw by bz ca cc cd cf cg ch ci ck cl cm cn co cr cu cv cw cx
cy cz de dj dk dm do dz ec ee eg eh er es et fi fj fk fm fo fr ga gb gd ge gf gg
gh gi gl gm gn gp gq gr gs gt gu gw gy hk hm hn hr ht hu id ie il im in io iq ir
is it je jm jo jp ke kg kh ki km kn kp kr kw ky kz la lb lc li lk lr ls lt lu lv
ly ma mc md me mf mg mh mk ml mm mn mo mp mq mr ms mt mu mv mw mx my mz na nc ne
nf ng ni nl no np nr nu nz om pa pe pf pg ph pk pl pm pn pr ps pt pw py qa re ro
rs ru rw sa sb sc sd se sg sh si sj sk sl sm sn so sr ss st sv sx sy sz tc td tf
tg th tj tk tl tm tn to tr tt tv tw tz ua ug um us uy uz va vc ve vg vi vn vu wf
ws ye yt za zm zw
""".split()

US_STATES = """
al ak az ar ca co ct de fl ga hi id il in ia ks ky la me md ma mi mn ms mo mt
ne nv nh nj nm ny nc nd oh ok or pa ri sc sd tn tx ut vt va wa wv wi wy dc
""".split()

CN_PROVINCES = """
bj tj he sx nm ln jl hl sh js zj ah fj jx sd ha hb hn gd gx hi cq sc gz yn
xz sn gs qh nx xj tw hk mo
""".split()


def canon(token: str) -> str:
    t = (token or "").strip().lower()
    t = t.strip(".,;:'\"")
    # Colons and whitespace both act as separators, so "ACMV:GH:1" and
    # "ACMV GH 1" canonicalize to the same token and stay in one group.
    t = re.sub(r"[:\s]+", "-", t)
    t = re.sub(r"-+", "-", t).strip("-")
    m = re.fullmatch(r"pv-?(\d{3,4})", t)
    return f"pv-{m.group(1)}" if m else t


def designation_from_title(title: str) -> str:
    """Extract a designation from a GenBank title, keeping multi-part codes.

    "isolate pawpaw 1-13 coat protein"        -> pawpaw 1-13
    "isolate ACMV_GH:AK8A:13, complete genome" -> ACMV_GH:AK8A:13
    "strain Marcus ... isolate SK-111pl"       -> SK-111pl   (isolate wins)
    """
    matches = list(KW_RE.finditer(title or ""))
    if not matches:
        return ""
    iso = [m for m in matches if m.group(0).strip().lower().startswith("isolate")]
    m = iso[0] if iso else matches[0]
    rest = re.split(r"[,;()]", title[m.end():], 1)[0]
    chunks: list[str] = []
    multiword = False
    for part in rest.split(":"):
        part = part.strip()
        if not part:
            break
        if " " in part:
            for w in part.split():
                w = w.strip(".")
                if not w or w.lower() in CONT_STOP:
                    break
                chunks.append(w)
                if len(chunks) >= 4:
                    break
            multiword = True
            break
        if part.lower() in CONT_STOP:
            break
        chunks.append(part)
        if len(chunks) >= 4:
            break
    raw = (" ".join(chunks) if multiword else ":".join(chunks)).strip(".")
    if raw.lower().startswith("dsmz"):
        pv = PV_RE.search(raw)
        raw = f"PV-{pv.group(1)}" if pv else raw
    return raw


def build_classifier(country_names: set[str], iso3s: set[str]):
    geo_hard = set(COUNTRY_ADJECTIVES) | country_names | iso3s
    geo_soft = set(ISO2) | set(US_STATES) | set(CN_PROVINCES)

    def classify(token: str) -> str:
        if not token or token in STOP_TOKENS:
            return "generic"
        if len(token) < 2 or token.isdigit():
            return "generic"
        if SAMPLE_LABEL_RE.match(token):
            return "generic"
        if AUTHORITY_RE.match(token) or token in AUTHORITY_TOKENS:
            return "authority"
        if token in geo_hard:
            return "geo_hard"
        if token in geo_soft:
            return "geo_soft"
        return "isolate_code"

    return classify


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip()).lower()


def uniq_display(values) -> list[str]:
    """Deduplicate by case-folded value while keeping the first spelling."""
    seen: set[str] = set()
    out: list[str] = []
    for v in values:
        v = (v or "").strip()
        if not v:
            continue
        k = norm(v)
        if k in seen:
            continue
        seen.add(k)
        out.append(v)
    return out


def first_year(text: str) -> int | None:
    m = re.search(r"\b(19|20)\d{2}\b", text or "")
    return int(m.group(0)) if m else None


def mint_id(key: str, length: int = 10) -> str:
    digest = hashlib.sha1(key.encode("utf-8")).digest()
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
    bits, out = int.from_bytes(digest, "big"), ""
    while len(out) < length:
        out += alphabet[bits & 31]
        bits >>= 5
    return ID_PREFIX + out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--info", type=Path, default=DEFAULT_INFO)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--registry", type=Path, default=None)
    ap.add_argument("--qualifiers", type=Path, default=None,
                    help="sidecar TSV (accession, isolate, strain) from "
                         "scripts/fetch_isolate_qualifiers.py; preferred over titles")
    ap.add_argument("--min-accessions", type=int, default=2)
    ap.add_argument("--today", default=date.today().isoformat())
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    registry_path = args.registry or (args.out / "isolate_registry.json")

    with open(args.info, encoding="utf-8", errors="replace", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        rows = list(reader)
        columns = reader.fieldnames or []

    # Structured qualifiers are preferred when the snapshot carries them.
    lower = {c.lower(): c for c in columns}
    col_isolate = lower.get("isolate")
    col_strain = lower.get("strain")
    structured = bool(col_isolate or col_strain)

    sidecar: dict[str, tuple[str, str]] = {}
    if args.qualifiers:
        with open(args.qualifiers, encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                acc = (row.get("accession") or "").strip()
                if acc:
                    sidecar[acc] = ((row.get("isolate") or "").strip(),
                                    (row.get("strain") or "").strip())

    country_names: set[str] = set()
    iso3s: set[str] = set()
    for r in rows:
        c = canon(norm(r.get("Country")))
        if c:
            country_names.add(c)
        i = canon(norm(r.get("Country_ISO3")))
        if i:
            iso3s.add(i)
    classify = build_classifier(country_names, iso3s)

    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    group_sources: dict[tuple[str, str], Counter] = defaultdict(Counter)
    group_raws: dict[tuple[str, str], Counter] = defaultdict(Counter)
    skipped_no_species = 0
    skipped_no_token = 0
    source_counts: Counter = Counter()

    for r in rows:
        species = (r.get("Species_ICTV") or "").strip()
        if not species:
            skipped_no_species += 1
            continue
        raw, source = "", ""
        side_iso, side_strain = sidecar.get((r.get("Accession") or "").strip(), ("", ""))
        if side_iso:
            raw, source = side_iso, "qualifier_isolate"
        elif side_strain:
            raw, source = side_strain, "qualifier_strain"
        elif col_isolate and (r.get(col_isolate) or "").strip():
            raw, source = r[col_isolate], "qualifier_isolate"
        elif col_strain and (r.get(col_strain) or "").strip():
            raw, source = r[col_strain], "qualifier_strain"
        else:
            raw, source = designation_from_title(r.get("GenBank_Title") or ""), "genbank_title"
        token = canon(raw)
        if not token:
            skipped_no_token += 1
            continue
        source_counts[source] += 1
        key = (species, token)
        groups[key].append(r)
        group_sources[key][source] += 1
        group_raws[key][raw] += 1

    token_species: dict[str, set[str]] = defaultdict(set)
    for species, token in groups:
        token_species[token].add(species)

    def host_evidence(token: str, recs: list[dict]) -> float:
        pat = re.compile(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])")
        return sum(1 for r in recs if pat.search(norm(r.get("Host")))) / len(recs)

    def geo_evidence(token: str, recs: list[dict]) -> float:
        needle = token.replace("-", "")
        hit = 0
        for r in recs:
            blob = norm(
                f"{r.get('Country','')} {r.get('Country_Subdivision','')} "
                f"{r.get('Country_ISO3','')} {r.get('Geo_Location','')}"
            ).replace("-", "")
            if needle and needle in blob:
                hit += 1
        return hit / len(recs)

    entities: list[dict] = []
    accessions_out: list[dict] = []
    excluded: Counter = Counter()

    for (species, token), recs in groups.items():
        if len(recs) < args.min_accessions:
            excluded["below_min_accessions"] += 1
            continue
        cls = classify(token)
        if cls in {"generic", "authority", "geo_hard"}:
            excluded[f"class_{cls}"] += 1
            continue
        if token in DESCRIPTOR_WORDS:
            excluded["descriptor"] += 1
            continue
        h_ev = host_evidence(token, recs)
        if h_ev >= 0.5:
            excluded["host_word"] += 1
            continue
        if len(token_species[token]) >= 5:
            excluded["poly_species"] += 1
            continue

        countries = uniq_display(
            (r.get("Country") or r.get("Country_ISO3") or "") for r in recs
        )
        hosts = uniq_display(r.get("Host") or "" for r in recs)
        segments = sorted({
            (r.get("Segment_std") or r.get("Segment") or "").strip()
            for r in recs
        } - {""})
        dates = sorted({(r.get("Collection_Date") or "").strip() for r in recs} - {""})
        years = sorted(y for y in (first_year(d) for d in dates) if y)
        g_ev = geo_evidence(token, recs)

        if cls == "geo_soft":
            if g_ev >= 0.5:
                excluded["geo_evidence"] += 1
                continue
            status, reason = "review", "geo_soft"
        elif len(countries) > 1:
            status, reason = "review", "multi_country"
        else:
            status, reason = "active", ""

        completeness = sum(bool(x) for x in (hosts, countries, dates))
        key = f"{species.lower()}\x1f{token}"
        iso_id = mint_id(key)
        main_source = group_sources[(species, token)].most_common(1)[0][0]
        main_raw = group_raws[(species, token)].most_common(1)[0][0]
        entities.append({
            "isolate_id": iso_id,
            "status": status,
            "review_reason": reason,
            "evidence_level": "sequence_derived",
            "designation_raw": main_raw,
            "designation_canon": token,
            "designation_source": main_source,
            "dsmz_pv_number": next(
                (m.group(1) for r in recs
                 if (m := PV_RE.search(r.get("GenBank_Title") or ""))), ""),
            "species_ictv": species,
            "family": (recs[0].get("Family") or "").strip(),
            "n_accessions": len(recs),
            "n_segments": len(segments),
            "segments": "|".join(segments[:12]),
            "hosts": "|".join(hosts[:6]),
            "n_hosts": len(hosts),
            "countries": "|".join(countries[:6]),
            "n_countries": len(countries),
            "collection_dates": "|".join(dates[:5]),
            "year_min": years[0] if years else "",
            "year_max": years[-1] if years else "",
            "accessions": ",".join(sorted((r.get("Accession") or "").strip() for r in recs)),
            "completeness": completeness,
            "multi_host": "1" if len(hosts) > 1 else "0",
            "collision_suspect": "1" if len(countries) > 1 else "0",
            "geo_evidence": round(g_ev, 3),
            "host_evidence": round(h_ev, 3),
            "token_class": cls,
        })

        for r in recs:
            accessions_out.append({
                "isolate_id": iso_id,
                "accession": (r.get("Accession") or "").strip(),
                "segment": (r.get("Segment_std") or r.get("Segment") or "").strip(),
                "length": (r.get("Length") or "").strip(),
                "molecule_type": (r.get("Molecule_type") or "").strip(),
                "nuc_completeness": (r.get("Nuc_Completeness") or "").strip(),
                "host": (r.get("Host") or "").strip(),
                "country": (r.get("Country") or r.get("Country_ISO3") or "").strip(),
                "geo_location": (r.get("Geo_Location") or "").strip(),
                "collection_date": (r.get("Collection_Date") or "").strip(),
                "release_date": (r.get("Release_Date") or "").strip(),
                "genbank_title": (r.get("GenBank_Title") or "").strip(),
            })

    # Deterministic order, and guard against hash collisions.
    entities.sort(key=lambda x: (-x["n_accessions"], x["species_ictv"], x["designation_canon"]))
    seen: dict[str, str] = {}
    for e in entities:
        key = f"{e['species_ictv'].lower()}\x1f{e['designation_canon']}"
        while e["isolate_id"] in seen and seen[e["isolate_id"]] != key:
            e["isolate_id"] = mint_id(key, length=len(e["isolate_id"]) - len(ID_PREFIX) + 4)
        seen[e["isolate_id"]] = key
        e["permalink"] = f"/i/{e['isolate_id']}"

    # Append-only registry.
    registry = {"version": 1, "algorithm": "sha1-base32", "updated": args.today, "entities": {}}
    if registry_path.exists():
        registry = json.loads(registry_path.read_text(encoding="utf-8"))
        registry.setdefault("entities", {})
    current = {e["isolate_id"]: e for e in entities}
    new_ids = 0
    for iso_id, e in current.items():
        rec = registry["entities"].get(iso_id)
        if rec is None:
            registry["entities"][iso_id] = {
                "first_seen": args.today,
                "last_seen": args.today,
                "species": e["species_ictv"],
                "designation": e["designation_canon"],
                "status": e["status"],
            }
            new_ids += 1
        else:
            rec["last_seen"] = args.today
            rec["status"] = e["status"]
    retired = 0
    for iso_id, rec in registry["entities"].items():
        if iso_id not in current and rec.get("status") != "retired":
            rec["status"] = "retired"
            retired += 1
    registry["updated"] = args.today

    stats = {
        "version": args.today,
        "source": str(args.info.relative_to(ROOT)).replace("\\", "/"),
        "structured_qualifiers": structured or bool(sidecar),
        "qualifier_sidecar_rows": len(sidecar),
        "input_records": len(rows),
        "skipped_no_species": skipped_no_species,
        "skipped_no_designation": skipped_no_token,
        "designation_sources": dict(source_counts),
        "entities_total": len(entities),
        "entities_active": sum(1 for e in entities if e["status"] == "active"),
        "entities_review": sum(1 for e in entities if e["status"] == "review"),
        "review_reasons": dict(Counter(e["review_reason"] for e in entities if e["status"] == "review")),
        "accession_rows": len(accessions_out),
        "multi_segment_entities": sum(1 for e in entities if e["n_segments"] >= 2),
        "multi_host_entities": sum(1 for e in entities if e["multi_host"] == "1"),
        "completeness_distribution": dict(Counter(str(e["completeness"]) for e in entities)),
        "excluded_groups": dict(excluded),
        "new_ids": new_ids,
        "retired_ids": retired,
        "registry_size": len(registry["entities"]),
    }

    if args.dry_run:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        return

    args.out.mkdir(parents=True, exist_ok=True)
    entity_fields = [
        "isolate_id", "status", "review_reason", "evidence_level", "designation_raw",
        "designation_canon", "designation_source", "dsmz_pv_number", "species_ictv",
        "family", "n_accessions", "n_segments", "segments", "hosts", "n_hosts",
        "countries", "n_countries", "collection_dates", "year_min", "year_max",
        "accessions", "completeness", "multi_host", "collision_suspect",
        "geo_evidence", "host_evidence", "token_class", "permalink",
    ]
    with open(args.out / "isolate_index.tsv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=entity_fields, delimiter="\t", lineterminator="\n")
        w.writeheader()
        for e in entities:
            w.writerow({k: e.get(k, "") for k in entity_fields})

    acc_fields = [
        "isolate_id", "accession", "segment", "length", "molecule_type",
        "nuc_completeness", "host", "country", "geo_location", "collection_date",
        "release_date", "genbank_title",
    ]
    with open(args.out / "isolate_accessions.tsv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=acc_fields, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(accessions_out)

    registry_path.write_text(
        json.dumps(registry, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
    )
    (args.out / "isolate_meta.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(json.dumps(stats, ensure_ascii=False, indent=2))
    print(f"\nwrote {args.out / 'isolate_index.tsv'}")
    print(f"wrote {args.out / 'isolate_accessions.tsv'}")
    print(f"wrote {registry_path}")
    print(f"wrote {args.out / 'isolate_meta.json'}")


if __name__ == "__main__":
    main()
