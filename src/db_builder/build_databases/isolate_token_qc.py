#!/usr/bin/env python3
"""Read-only QC pass over the isolate-designation grouping rules.

Reads data/site/Plant_Virus_Full.Info.tsv, classifies the isolate/strain token
found in GenBank_Title, and writes measured counts to out/isolate_qc/.

Mints no ids, writes no canonical data. Purpose: decide how many isolate
entities the existing metadata can honestly support, and how many would be
collisions, before committing to PVDB-I.

Token classes:
  generic     -- stoplist word, single character, or purely numeric
  geo_hard    -- country name, ISO3 code, country adjective, state/province full name
  geo_soft    -- 2-letter country/state/province code (ambiguous, reviewed by evidence)
  authority   -- depositor or collection code (DSMZ, NPPO-XX, ATCC, ...)
  isolate_code-- everything else

Tiers (a group is a (species, token) pair):
  A_clean      isolate_code, >=N accessions, one country, one host
  A_relaxed    isolate_code, >=N accessions, one country        (multi-host allowed)
  A_geo_soft   geo_soft,      >=N accessions, one country, geo evidence >= 0.5
  B_conflict   isolate_code, >=N accessions, >1 country
  X_excluded   generic / authority / geo_hard

Usage:
  python -I src/db_builder/build_databases/isolate_token_qc.py
  python -I src/db_builder/build_databases/isolate_token_qc.py --min-accessions 3
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
DEFAULT_INFO = ROOT / "data" / "site" / "Plant_Virus_Full.Info.tsv"
DEFAULT_OUT = ROOT / "out" / "isolate_qc"

# ---------------------------------------------------------------------------
# token extraction
# ---------------------------------------------------------------------------

KW_RE = re.compile(r"\b(?:isolate|strain|variant|pathotype)\s+", re.I)
PV_RE = re.compile(r"\bPV[-\s]?(\d{3,4})\b", re.I)

# Words that end the designation rather than continue it. Without this, a
# two-word code ("pawpaw 1-13") is truncated to its first word and unrelated
# isolates collapse into one group.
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

AUTHORITY_RE = re.compile(
    r"^(dsmz|nppo|atcc|evag|inra|cirad|usda|q-?bank|icrisat|ipgr[is]?)(?:[-_\s].*)?$",
    re.I,
)
AUTHORITY_TOKENS = {"dsmz", "nppo", "atcc", "evag", "inra", "cirad", "usda"}

# Descriptors that read like a designation but carry no identity.
DESCRIPTOR_WORDS = {
    "recombinant", "rec", "recomb", "isolate", "wild", "type", "mutant", "clone",
    "variant", "sample", "field", "natural", "infected", "symptomatic",
    "asymptomatic", "unknown", "unnamed", "original", "reference", "vaccine",
    "attenuated", "mild", "severe", "isolate1", "isolate2", "isolate3",
    "isolate4", "isolate5", "isolates", "consensus", "representative", "local",
    "isolate-a", "isolate-b", "isolate-c", "isolate-d", "isolate-e",
}

# Country names as they appear in the Country column are added at runtime.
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
    t = re.sub(r"\s+", "-", t)
    t = re.sub(r"-+", "-", t).strip("-")
    m = re.fullmatch(r"pv-?(\d{3,4})", t)
    if m:
        return f"pv-{m.group(1)}"
    return t


def extract_token(title: str) -> tuple[str, str]:
    """Return (canonical token, raw token). Empty token when none found.

    Reads up to three words after the keyword, stopping at punctuation or a
    continuation stopword, so "isolate pawpaw 1-13 coat protein" yields
    "pawpaw-1-13" rather than "pawpaw".
    """
    m = KW_RE.search(title or "")
    if not m:
        return "", ""
    rest = re.split(r"[,;:()\[\]]", title[m.end():], 1)[0]
    words: list[str] = []
    for w in rest.split()[:4]:
        w = w.strip(".").strip()
        if not w or w.lower() in CONT_STOP:
            break
        words.append(w)
        if len(words) == 3:
            break
    raw = " ".join(words)
    if raw.lower().startswith("dsmz"):
        pv = PV_RE.search(raw)
        raw = f"PV-{pv.group(1)}" if pv else raw
    return canon(raw), raw


def build_classifier(country_names: set[str], iso3s: set[str]):
    geo_hard = set(COUNTRY_ADJECTIVES) | country_names | iso3s
    geo_soft = set(ISO2) | set(US_STATES) | set(CN_PROVINCES)

    def classify(token: str) -> str:
        if not token or token in STOP_TOKENS:
            return "generic"
        if len(token) < 2 or token.isdigit():
            return "generic"
        if AUTHORITY_RE.match(token) or token in AUTHORITY_TOKENS:
            return "authority"
        if token in geo_hard:
            return "geo_hard"
        if token in geo_soft:
            return "geo_soft"
        return "isolate_code"

    return classify


# ---------------------------------------------------------------------------
# grouping
# ---------------------------------------------------------------------------

def norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip()).lower()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--info", type=Path, default=DEFAULT_INFO)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--min-accessions", type=int, default=2)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    with open(args.info, encoding="utf-8", errors="replace", newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))

    # Country vocabulary is derived from the data, so it tracks the snapshot.
    country_names: set[str] = set()
    iso3s: set[str] = set()
    for r in rows:
        c = norm(r.get("Country"))
        if c:
            country_names.add(c)
        i = norm(r.get("Country_ISO3"))
        if i:
            iso3s.add(i)

    classify = build_classifier(country_names, iso3s)

    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    no_token = generic = 0
    for r in rows:
        token, _raw = extract_token(r.get("GenBank_Title") or "")
        if not token:
            no_token += 1
            continue
        if classify(token) == "generic":
            generic += 1
            continue
        groups[(r.get("Species_ICTV") or "", token)].append(r)

    def geo_evidence(token: str, recs: list[dict]) -> float:
        """Fraction of records whose location text contains the token."""
        if not recs:
            return 0.0
        hit = 0
        needle = token.replace("-", "")
        for r in recs:
            blob = norm(
                f"{r.get('Country','')} {r.get('Country_Subdivision','')} "
                f"{r.get('Country_ISO3','')} {r.get('Geo_Location','')}"
            ).replace("-", "")
            if needle and needle in blob:
                hit += 1
        return hit / len(recs)

    def host_evidence(token: str, recs: list[dict]) -> float:
        """Fraction of records whose Host text contains the token as a word."""
        pat = re.compile(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])")
        hit = sum(1 for r in recs if pat.search(norm(r.get("Host"))))
        return hit / len(recs) if recs else 0.0

    token_species: dict[str, set[str]] = defaultdict(set)
    for (species, token) in groups:
        token_species[token].add(species)

    def summarize(key: tuple[str, str], recs: list[dict]) -> dict:
        species, token = key
        cls = classify(token)
        countries = {
            norm(r.get("Country")) or norm(r.get("Country_ISO3"))
            for r in recs
            if (r.get("Country") or r.get("Country_ISO3"))
        }
        hosts = {norm(r.get("Host")) for r in recs if r.get("Host")}
        segs = {
            (r.get("Segment_std") or r.get("Segment") or "").strip()
            for r in recs
        } - {""}
        dates = {(r.get("Collection_Date") or "").strip() for r in recs} - {""}
        h_ev = host_evidence(token, recs)
        if token in DESCRIPTOR_WORDS:
            semantic = "descriptor"
        elif h_ev >= 0.5:
            semantic = "host_word"
        elif len(token_species[token]) >= 5:
            semantic = "poly_species"
        else:
            semantic = "ok"
        return {
            "species_ictv": species,
            "isolate_token": token,
            "token_class": cls,
            "semantic": semantic,
            "n_accessions": len(recs),
            "n_countries": len(countries),
            "n_hosts": len(hosts),
            "n_segments": len(segs),
            "geo_evidence": round(geo_evidence(token, recs), 3),
            "host_evidence": round(h_ev, 3),
            "n_species_with_token": len(token_species[token]),
            "accessions": ",".join(sorted(r.get("Accession") or "" for r in recs)),
            "countries": "|".join(sorted(countries)),
            "hosts": "|".join(sorted(hosts)),
            "segments": "|".join(sorted(segs)[:12]),
            "collection_dates": "|".join(sorted(dates)[:5]),
        }

    N = args.min_accessions
    tiers: dict[str, list[dict]] = defaultdict(list)
    for key, recs in groups.items():
        if len(recs) < N:
            continue
        s = summarize(key, recs)
        cls = s["token_class"]
        if cls in {"generic", "authority", "geo_hard"}:
            tiers["X_excluded"].append(s)
        elif s["semantic"] != "ok":
            tiers["X_semantic"].append(s)
        elif cls == "geo_soft":
            if s["geo_evidence"] >= 0.5:
                tiers["X_excluded"].append(s)
            elif s["n_countries"] <= 1:
                tiers["A_geo_soft"].append(s)
            else:
                tiers["B_conflict"].append(s)
        elif s["n_countries"] > 1:
            tiers["B_conflict"].append(s)
        elif s["n_hosts"] <= 1:
            tiers["A_clean"].append(s)
        else:
            tiers["A_relaxed"].append(s)

    fields = [
        "species_ictv", "isolate_token", "token_class", "semantic", "n_accessions",
        "n_countries", "n_hosts", "n_segments", "geo_evidence", "host_evidence",
        "n_species_with_token", "accessions", "countries", "hosts", "segments",
        "collection_dates",
    ]
    for name in ("A_clean", "A_relaxed", "A_geo_soft", "B_conflict", "X_excluded", "X_semantic"):
        rows_out = sorted(tiers[name], key=lambda x: -x["n_accessions"])
        path = args.out / f"{name.lower()}.tsv"
        with open(path, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields, delimiter="\t", lineterminator="\n")
            w.writeheader()
            w.writerows(rows_out)

    # Token-level rollup: which designations cause the most collisions.
    token_stats: dict[str, dict] = {}
    for key, recs in groups.items():
        token = key[1]
        st = token_stats.setdefault(
            token, {"token": token, "class": classify(token), "groups": 0, "records": 0}
        )
        st["groups"] += 1
        st["records"] += len(recs)
    with open(args.out / "token_classes.tsv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(
            f, fieldnames=["token", "class", "groups", "records"],
            delimiter="\t", lineterminator="\n",
        )
        w.writeheader()
        w.writerows(sorted(token_stats.values(), key=lambda x: -x["records"]))

    def total(name: str) -> tuple[int, int]:
        return len(tiers[name]), sum(x["n_accessions"] for x in tiers[name])

    summary = {
        "input_records": len(rows),
        "records_without_token": no_token,
        "records_generic_token": generic,
        "candidate_groups_all": len(groups),
        "min_accessions": N,
        "tiers": {
            name: {"groups": total(name)[0], "records": total(name)[1]}
            for name in (
                "A_clean", "A_relaxed", "A_geo_soft", "B_conflict",
                "X_excluded", "X_semantic",
            )
        },
        "semantic_flags": dict(Counter(s["semantic"] for s in tiers["X_semantic"])),
        "country_vocabulary": {
            "names": len(country_names),
            "iso3": len(iso3s),
        },
    }
    (args.out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("\nTop 15 A_clean by accessions:")
    for s in sorted(tiers["A_clean"], key=lambda x: -x["n_accessions"])[:15]:
        print(
            f"  {s['n_accessions']:>4}  {s['isolate_token']:<16} "
            f"{s['species_ictv'][:42]:<42} {s['countries'][:24]}"
        )
    print("\nTop 15 B_conflict by accessions (review queue):")
    for s in sorted(tiers["B_conflict"], key=lambda x: -x["n_accessions"])[:15]:
        print(
            f"  {s['n_accessions']:>4}  {s['isolate_token']:<16} "
            f"{s['species_ictv'][:36]:<36} {s['countries'][:40]}"
        )
    print(f"\nwrote {args.out}")


if __name__ == "__main__":
    main()
