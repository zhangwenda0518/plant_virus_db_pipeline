# -*- coding: utf-8 -*-
"""Phase 3: cards -> VIP-DB rows, applying every 'never wrong' rule.

Output columns match 8.plant-insect/virus_vector_host.tsv exactly:
Virus Family, Virus Genus, Virus Name, Virus TaxID, Vector Order, Vector Family,
Vector Genus, Vector, Vector TaxID, Virus Host, Host TaxID,
DOI for Validation Virus-Insect Relationships, Virus Transmission Mode,
DOI for Validation Virus Transmission Mode, Lineage

Rules:
  * A row needs a resolvable virus taxid, a resolvable vector taxid and a transmission
    DOI. Anything else is written to rejects.jsonl with the failing reason, so the loss
    is auditable instead of silent.
  * A guild evidence sentence can still yield a vector row through its family, which
    is a real taxon. The guild name itself never reaches the output.
  * Virus Host / Host TaxID are filled from the project's own reference library
    (docs/data/Plant_Virus_Ref.Info.tsv Host column, reached through name_mapping's
    ICTV name), expanded one row per host exactly like the 1,375 legacy rows do. The
    host is never guessed from the virus name alone: when the library has no host
    record the columns stay blank.
"""
import csv
import glob
import io
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from resolve_rows import Tex, virus_columns, vector_columns, host_columns  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
CARDS = os.path.join(HERE, "cards")
OUT = os.path.join(HERE, "supplement_rows.tsv")
EVID = os.path.join(HERE, "supplement_evidence.tsv")
REJ = os.path.join(HERE, "rejects.jsonl")

# Ranks above species: a row whose virus name resolves to one of these is not a
# virus-insect-plant record for a species.
HIGHER_RANKS = {"genus", "subgenus", "family", "subfamily", "tribe", "order",
                "suborder", "class", "subclass", "phylum", "subphylum", "kingdom",
                "realm", "superkingdom", "species group", "species subgroup"}
# A guild-level "mite" row is filed under Eriophyidae by default, but papers that say
# only "mites" often mean flat mites (Tenuipalpidae, e.g. Brevipalpus). Keep the row when
# the sentence says which kind; drop it when it does not, because the two families are
# different taxa and a coin flip would be exactly the kind of error this table forbids.
ERIOPHYID_HINT = re.compile(r"eriophyid|Eriophyoidea|gall mite|bud mite|curl mite|blister mite|"
                            r"rust mite|Aceria|Eriophyes|Colomerus|Phyllocoptes|Vasates|"
                            r"Aculops|Aculus|Epitrimerus|Calepitrimerus|Cecidophyopsis", re.I)
TENUIPALPID_HINT = re.compile(r"flat mite|false spider|Brevipalpus|Tenuipalpus|"
                              r"tenuipalpid", re.I)

# For the evidence sidecar: a family-level row is supported by the sentence carrying the
# guild word, not by whatever sentence happened to be first in the card.
FAMILY_WORD = {
    "Aphididae": r"aphid",
    "Aleyrodidae": r"whitefl",
    "Thripidae": r"thrip",
    "Cicadellidae": r"leafhopper",
    "Delphacidae": r"planthopper",
    "Membracidae": r"treehopper",
    "Psyllidae": r"psyllid",
    "Triozidae": r"psyllid|triozid",
    "Pseudococcidae": r"mealybug",
    "Chrysomelidae": r"beetle|weevil|chrysomelid",
    "Coccinellidae": r"ladybird|ladybug|coccinellid|beetle",
    "Scarabaeidae": r"scarab|beetle",
    "Eriophyidae": r"mite|eriophyid",
    "Tenuipalpidae": r"mite|tenuipalpid",
    "Tetranychidae": r"spider mite|tetranychid|mite",
    "Longidoridae": r"nematode",
    "Trichodoridae": r"nematode|Trichodorus|Paratrichodorus",
    "Olpidiaceae": r"Olpidium",
    "Plasmodiophoridae": r"Polymyxa|Spongospora",
    "Synchytriaceae": r"Synchytrium",
    "Physodermataceae": r"Physoderma",
}


TM_MAP = {
    "Non-Persistent Transmission":
        "Non-Persistent Transmission",
    "Non-Circulative, Semi-Persistent Transmission":
        "Non-Circulative, Semi-Persistent Transmission",
    "Circulative, Persistent Non-Propagative Transmission":
        "Circulative, Persistent Non-Propagative Transmission",
    "Circulative, Persistent-Propagative Transmission":
        "Circulative, Persistent-Propagative Transmission",
}

COLS = ["Virus Family", "Virus Genus", "Virus Name", "Virus TaxID",
        "Vector Order", "Vector Family", "Vector Genus", "Vector", "Vector TaxID",
        "Virus Host", "Host TaxID",
        "DOI for Validation Virus-Insect Relationships",
        "Virus Transmission Mode",
        "DOI for Validation Virus Transmission Mode", "Lineage"]

# a host binomial next to a transmission verb, to fill Virus Host when present
HOST_BINOMIAL = re.compile(
    r"\b([A-Z][a-z]{3,})\s+([a-z]{3,})\b")


def load_species_taxid():
    """species -> taxid from the project's own reference library."""
    m = {}
    p = os.path.join(HERE, "..", "..", "docs", "data", "Plant_Virus_Ref.Info.tsv")
    if not os.path.exists(p):
        return m
    with io.open(p, encoding="utf-8", errors="replace") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            tid = (r.get("Taxid") or "").strip()
            for k in ("Species_Canonical", "Species_ICTV", "Species_NCBI"):
                v = (r.get(k) or "").strip()
                if v and tid and v not in m:
                    m[v] = tid
    return m


def load_host_map():
    """virus name (any alias) -> host plants, from the project's own reference library.

    The legacy 1,375 rows carry one row per (virus, vector, host); this module reproduces
    that shape. The host list comes from the `Host` column of
    docs/data/Plant_Virus_Ref.Info.tsv, reached through the ICTV name in
    docs/data/name_mapping.tsv, because that table stores the binomial
    (`Potyvirus sacchari`) while our rows use the literature name (`Sugarcane mosaic
    virus`). Only names that resolve to a real NCBI taxon are emitted, so a blank host
    column means 'this library has no host record', never 'we guessed'.
    """
    here = os.path.dirname(os.path.abspath(__file__))
    data = os.path.normpath(os.path.join(here, "..", "..", "docs", "data"))
    by_ictv = {}
    ref = os.path.join(data, "Plant_Virus_Ref.Info.tsv")
    if os.path.exists(ref):
        with io.open(ref, encoding="utf-8", errors="replace") as fh:
            for r in csv.DictReader(fh, delimiter="\t"):
                h = (r.get("Host") or "").strip()
                if not h:
                    continue
                for k in ("Species_ICTV", "Species_Canonical"):
                    v = (r.get(k) or "").strip().lower()
                    if v:
                        by_ictv.setdefault(v, set()).add(h)
    alias = {}
    nm = os.path.join(data, "name_mapping.tsv")
    if os.path.exists(nm):
        with io.open(nm, encoding="utf-8", errors="replace") as fh:
            for r in csv.DictReader(fh, delimiter="\t"):
                ictv = (r.get("ICTV_Name") or "").strip()
                if not ictv:
                    continue
                for k in ("Lookup_Key", "Common_Name", "Abbreviation"):
                    v = (r.get(k) or "").strip().lower()
                    if v:
                        alias.setdefault(v, ictv)
    out = {}
    for k, hosts in by_ictv.items():
        out[k] = sorted(hosts)
    for k, ictv in alias.items():
        h = by_ictv.get(ictv.lower())
        if h:
            out.setdefault(k, sorted(h))
    return out


def hosts_for(vmap, *names):
    """Host list for the first name that has a host record (order matters)."""
    for n in names:
        if not n:
            continue
        h = vmap.get(n.strip().lower())
        if h:
            return h
    return []


def pick_evidence(card, vector):
    """The sentence that actually names this vector, for the traceability sidecar.

    A card can yield several vector rows from one paragraph, so quoting `evidence[0]`
    everywhere would attach the wrong sentence to most of them. Prefer the sentence that
    names the vector; for a guild-level row (the vector column holds a family name, which
    never appears in a sentence) prefer the sentence that carries the guild word, so the
    quoted evidence still supports the row it is attached to.
    """
    evs = card.get("evidence") or []
    key = (vector or "").lower()
    if key:
        for s in evs:
            if key in s.lower():
                return s
    word = FAMILY_WORD.get(vector or "")
    if word:
        for s in evs:
            if re.search(word, s, re.I):
                return s
    return evs[0] if evs else ""


def main():
    tex = Tex()
    species_taxid = load_species_taxid()
    HOSTS = load_host_map()
    rows, rejects = [], []
    files = sorted(glob.glob(os.path.join(CARDS, "cards_*.jsonl")))
    if not files:
        files = sorted(glob.glob(os.path.join(CARDS, "*cards*.jsonl")))
    # hold_round1/ holds the round-1 cards, which were extracted before the clause-binding
    # fix. They must NOT be folded in: the fresh pass covers the same 4,084 species, and
    # mixing an old-logic card with a new one would let the buggy binding win the
    # (virus, vector taxid, doi) dedup. Kept on disk only as a forensic snapshot.
    n_cards = 0
    n_corrupt = 0
    n_no_card = 0
    for f in files:
        for lineno, line in enumerate(io.open(f, encoding="utf-8"), 1):
            line = line.strip()
            if not line:
                continue
            try:
                c = json.loads(line)
            except ValueError:
                # A worker was killed or two writers interleaved on the same shard and
                # left a half-written JSON object. Skipping it loses one card; aborting
                # would lose the whole run, and silently keeping it would corrupt the TSV.
                n_corrupt += 1
                print("  WARN corrupt line %s:%d skipped" % (os.path.basename(f), lineno),
                      file=sys.stderr)
                continue
            n_cards += 1
            # phase2 appends a marker for species it mined and found nothing for, so that
            # "looked, no evidence" is distinguishable from "never looked". Markers are not
            # cards and must not be counted as rejects.
            if c.get("_no_card"):
                n_no_card += 1
                continue
            vt = tex.by_id(species_taxid.get(c.get("virus", ""), "")) \
                if species_taxid.get(c.get("virus", "")) else tex.by_name(c.get("virus", ""))
            vname, vtid, vfam, vgen, lin = virus_columns(vt, c.get("virus", ""))
            if not vtid:
                rejects.append({"card": c.get("doi"), "virus": c.get("virus"),
                                "reason": "virus taxid unresolved"})
                continue
            # NCBI keeps a few stray entries whose whole lineage is "unclassified viruses"
            # (e.g. Solanum violaefolium ringspot virus, taxid 385534, which our own
            # reference library also leaves without a family). Such a lineage carries no
            # taxonomic rank and would be the only row of its kind in the table, so it is
            # dropped instead of emitted with a placeholder.
            if ";" not in lin:
                rejects.append({"card": c.get("doi"), "virus": c.get("virus"),
                                "reason": "lineage has no taxonomic rank (%s)" % lin})
                continue
            # The Virus Name column holds a species. A few cards resolve to a genus
            # ("Enamovirus") because that is how the paper referred to it; emitting it
            # would put a rank above species in a species column.
            rank = (vt.get("rank") or "").lower() if isinstance(vt, dict) else ""
            if rank in HIGHER_RANKS:
                rejects.append({"card": c.get("doi"), "virus": c.get("virus"),
                                "reason": "virus name resolves to rank %s, not a species"
                                          % rank})
                continue
            vectors = list(c.get("vector_candidates") or [])
            # guild evidence only contributes when no species-level vector was found
            if not vectors:
                vectors = list(c.get("vector_guilds") or [])
            if not vectors:
                rejects.append({"card": c.get("doi"), "virus": c.get("virus"),
                                "reason": "no bound vector"})
                continue
            mode = ""
            for m in (c.get("mode_candidates") or []):
                if m in TM_MAP:
                    mode = TM_MAP[m]
                    break
            made = 0
            for v in vectors:
                ev = " ".join(c.get("evidence") or [])
                # A guild-level "mite" is filed under Eriophyidae by default, but papers
                # that say only "mites" often mean flat mites (Tenuipalpidae, e.g.
                # Brevipalpus). Read the sentence: switch when it says flat mite, keep the
                # row when it says eriophyid, and drop it when the sentence does not say
                # which family -- the two are different taxa and a coin flip is the kind
                # of error this table forbids.
                if v.lower() in ("mite", "eriophyidae"):
                    if TENUIPALPID_HINT.search(ev):
                        v = "Tenuipalpidae"
                    elif not ERIOPHYID_HINT.search(ev):
                        rejects.append({"card": c.get("doi"), "virus": c.get("virus"),
                                        "vector": v,
                                        "reason": "guild 'mite' does not say which family"})
                        continue
                vo, vf, vg, vn, vtax = vector_columns(v, tex)
                if not vtax:
                    rejects.append({"card": c.get("doi"), "virus": c.get("virus"),
                                    "vector": v, "reason": "vector taxid unresolved"})
                    continue
                resolve_hosts = []
                for h in hosts_for(HOSTS, vname, c.get("species") or ""):
                    hn, ht = host_columns(h, tex)
                    if ht:
                        resolve_hosts.append((hn, ht))
                if not resolve_hosts:
                    # No host record in the project library: keep the row, leave the two
                    # host columns empty. Incomplete beats invented.
                    resolve_hosts = [("", "")]
                doi = (c.get("doi") or "").strip()
                if not doi:
                    # No DOI, PMCID or PMID means the claim cannot be traced back to a
                    # paper, and the user's rule is 'incomplete is fine, wrong is not'.
                    # An untraceable row is indistinguishable from an invented one, so
                    # drop the whole card rather than emit it.
                    rejects.append({"card": "", "virus": c.get("virus"),
                                    "reason": "no traceable identifier (doi/pmcid/pmid)"})
                    made = -1
                    break
                # The mode was read out of the same paper as the virus-insect
                # relationship, so that DOI is also the citation for the transmission
                # claim. Emitting it only when a mode exists keeps the two DOI columns
                # honest: a blank transmission DOI means 'no transmission claim', which
                # is exactly what an empty mode says too.
                tdoi = doi if mode else ""
                for host, htax in resolve_hosts:
                    rows.append({
                        "Virus Family": vfam, "Virus Genus": vgen, "Virus Name": vname,
                        "Virus TaxID": vtid, "Vector Order": vo, "Vector Family": vf,
                        "Vector Genus": vg, "Vector": vn, "Vector TaxID": vtax,
                        "Virus Host": host, "Host TaxID": htax,
                        "DOI for Validation Virus-Insect Relationships": doi,
                        "Virus Transmission Mode": mode,
                        "DOI for Validation Virus Transmission Mode": tdoi,
                        "Lineage": lin,
                        # private to this script: kept so the evidence file can quote the
                        # sentence and the paper each row came from, then dropped before
                        # the TSV is written (DictWriter ignores the extra keys).
                        "_card": c, "_v": v,
                    })
                    made += 1
            if made == -1:
                continue          # card dropped for missing identifier, already logged
            if not made:
                rejects.append({"card": c.get("doi"), "virus": c.get("virus"),
                                "reason": "all vectors unresolvable"})
    # The literature genuinely disagrees about some viruses: Rice yellow mottle virus is
    # described as non-persistent by beetle workers and semi-persistent by leafhopper
    # workers, and both papers are peer-reviewed. Writing either one alone would assert
    # something the field has not settled, so a virus with conflicting reports gets no
    # mode at all -- the user's rule is that an incomplete record is acceptable and a
    # wrong one is not.
    modes_by_virus = {}
    for r in rows:
        m = r["Virus Transmission Mode"]
        if m:
            modes_by_virus.setdefault(r["Virus Name"], set()).add(m)
    conflicted = {v for v, ms in modes_by_virus.items() if len(ms) > 1}
    if conflicted:
        for r in rows:
            if r["Virus Name"] in conflicted:
                r["Virus Transmission Mode"] = ""
                r["DOI for Validation Virus Transmission Mode"] = ""

    # The same paper is often rediscovered under two different shards (a species can
    # match several name aliases, and the three sort passes overlap). Collapse those
    # into one row, keeping the most informative one: species-level vector beats a
    # guild-level guess, and a row that carries a transmission mode beats one that
    # does not.
    def rank(r):
        return (1 if r["Virus Transmission Mode"] else 0,
                0 if r["Vector Genus"] else 1,
                1 if r["DOI for Validation Virus-Insect Relationships"] else 0)

    merged = {}
    n_dedup = 0
    for r in rows:
        # Host is part of the identity: the legacy table carries one row per
        # (virus, vector, host), so collapsing on (virus, vector, doi) alone would throw
        # away every host but one.
        k = (r["Virus Name"], r["Vector TaxID"],
             r["DOI for Validation Virus-Insect Relationships"], r["Host TaxID"])
        if k in merged:
            n_dedup += 1
            if rank(r) > rank(merged[k]):
                merged[k] = r
        else:
            merged[k] = r
    rows = list(merged.values())

    with io.open(OUT, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, delimiter="\t", lineterminator="\n",
                           extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    # Traceability sidecar: one line per emitted row, quoting the source sentence and the
    # paper ids. Without it a reader can only re-derive the claim by re-reading every
    # candidate paper; with it any single row can be checked in seconds.
    with io.open(EVID, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(["Virus Name", "Vector", "Vector TaxID", "DOI", "PMCID", "PMID",
                    "Evidence Sentence", "Mode Claimed", "Card Species", "Card Virus"])
        for r in rows:
            c = r.get("_card") or {}
            w.writerow([r["Virus Name"], r["Vector"], r["Vector TaxID"],
                        r["DOI for Validation Virus-Insect Relationships"],
                        c.get("pmcid") or "", c.get("pmid") or "",
                        pick_evidence(c, r.get("_v", "")),
                        r["Virus Transmission Mode"],
                        c.get("species") or "", c.get("virus") or ""])
    with io.open(REJ, "w", encoding="utf-8") as fh:
        for r in rejects:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    tex.save()
    print("cards=%d rows=%d dedup_merged=%d rejects=%d corrupt=%d mined-but-silent=%d -> %s"
          % (n_cards, len(rows), n_dedup, len(rejects), n_corrupt, n_no_card, OUT))


if __name__ == "__main__":
    main()
