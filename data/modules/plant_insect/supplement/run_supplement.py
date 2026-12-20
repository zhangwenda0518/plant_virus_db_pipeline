# -*- coding: utf-8 -*-
"""Two-phase literature sweep over the project's own plant virus canon.

Phase 1 (cheap): Europe PMC search only. For each species decide whether any
                 peer-reviewed paper plausibly reports its vector/transmission
                 biology. Writes hits_{shard}.jsonl.
Phase 2 (expensive): fetch open-access full text for the shortlisted papers only,
                 extract layered evidence sentences, write cards_{shard}.jsonl.

Splitting the phases matters: 4k species x ~8 open-access downloads would be tens
of thousands of requests, and most species have no on-topic paper at all.

Usage
  python run_supplement.py --phase1 --shard 0 --nshards 8
  python run_supplement.py --phase2 --shard 0 --nshards 8
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vipmine import (CARDS, epmc_fulltext, epmc_search, make_card,  # noqa: E402
                     paper_on_topic, PREPRINT_RE, acronyms, net_tripped,
                     net_stats, net_wait)

HERE = Path(__file__).resolve().parent
HITS = HERE / "hits"
MAX_KEEP = 30

# names that betray a non-plant host: we are a plant virus database
NONPLANT_NAME_RE = re.compile(
    r"fungus|fungal|mycovirus|phage|bacteri|archae|insect|mite|nematode|"
    r"alga|protist|protozo|yeast|human|mammal|avian|fish|amphibian|reptile|"
    r"vertebrate|invertebrate|mosquito|tick|spider|ant\b|bee\b|wasp|cricket|"
    r"drosophila|aphid|whitefl|thrip|leafhopper|planthopper|psyllid|mealybug|"
    r"virome|metagenom|rhizosphere|soil-associated|wastewater|sewage", re.I)


def load_targets(limit_family: str = "") -> list[dict]:
    rows = list(csv.DictReader((HERE / "universe_project.tsv").open(encoding="utf-8"),
                               delimiter="\t"))
    only = None
    pf = HERE / "targets_priority.json"
    if pf.exists():
        try:
            only = set(json.loads(pf.read_text(encoding="utf-8")))
        except Exception:
            only = None
    out = []
    for r in rows:
        if r["coverage"] == "real_rel" or r["nonvector_family"] == "1":
            continue
        sp = r["species"]
        if NONPLANT_NAME_RE.search(sp) or NONPLANT_NAME_RE.search(r["search_name"]):
            continue
        if not r["family"] and not r["taxid"]:
            continue
        if only is not None and sp not in only:
            continue
        if limit_family and r["family"] not in set(limit_family.split(",")):
            continue
        out.append(r)
    # richest-signal targets first: WUR already hints a vector -> most likely to resolve
    order = {"wur_only": 0, "unstudied": 1, "nothing": 2}
    out.sort(key=lambda r: (order.get(r["coverage"], 3), -int(r["wur_refs"] or 0),
                            r["family"], r["species"]))
    return out


def literature_names(row: dict):
    """Split aliases into (phrase_names, abbreviations).

    Phrase names are safe to search on their own. Bare abbreviations are not: Europe PMC
    matches them loosely, so a query for 'SCMV' also pulls human cytomegalovirus papers.
    Abbreviations are therefore only used when they co-occur with a phrase name.
    """
    phrases = []
    for cn in (row.get("common_names") or "").split("|"):
        cn = re.sub(r"\s*[\[(][^\])]*[\])]\s*$", "", cn.strip()).strip()
        if len(re.sub(r"[^A-Za-z0-9]", "", cn)) >= 6:
            phrases.append(cn)
    base = re.sub(r"\s*[\[(][^\])]*[\])]\s*$", "", (row.get("search_name") or "")).strip()
    if base:
        phrases.append(base)
    abbrevs = [a.strip() for a in (row.get("abbrevs") or "").split(";") if a.strip()]
    abbrevs = [a for a in abbrevs
               if 3 <= len(a) <= 10 and re.fullmatch(r"[A-Za-z][A-Za-z0-9\-]*", a)]
    return list(dict.fromkeys(phrases)), list(dict.fromkeys(abbrevs))


VECTOR_TERMS = ""  # intentionally empty: see build_query docstring


def build_query(name, abbrevs, common=""):
    """Virus-name-only query.

    Measured on Europe PMC for 'Sugarcane mosaic virus':
        name only                     -> 20/20 on-topic hits
        name AND (aphid* OR ...)      ->  4/20
        name AND ("transmitted by")   ->  1/20
    Adding vector vocabulary makes the engine prefer cross-topic reviews over the
    virus-specific transmission papers we actually need. Retrieval therefore stays on
    the name, and vector/transmission facts are recovered afterwards by per-sentence
    extraction guarded by a strict vector whitelist (vipmine.make_card).
    """
    row = {"search_name": name, "abbrevs": abbrevs, "common_names": common}
    phrases, abs_ = literature_names(row)
    terms = ['"%s"' % p for p in phrases]
    if abs_:
        guarded = " OR ".join('"%s"' % a for a in abs_)
        anchor = " OR ".join('"%s"' % p for p in phrases[:2])
        terms.append("((%s) AND (%s))" % (guarded, anchor))
    return "(%s)" % " OR ".join(terms)


def phase1(shard: int, nshards: int, per_query: int, limit_family: str,
           a_fresh: bool = False) -> None:
    tg = load_targets(limit_family)
    tg = tg[shard::max(1, nshards)]
    HITS.mkdir(exist_ok=True)
    out = HITS / f"hits_{shard:02d}.jsonl"
    # Resume by default: read the species already recorded and skip them, then append. A
    # process killed mid-shard leaves a file that is short, never stale-but-complete, and
    # never throws away the targets already searched successfully. `--fresh` truncates when
    # the query itself changed and the old answers no longer count.
    if a_fresh and out.exists():
        out.write_text("", encoding="utf-8")
    done_species = set()
    n_hit = 0
    if out.exists():
        for line in out.open(encoding="utf-8", errors="replace"):
            try:
                d = json.loads(line)
            except ValueError:
                continue
            done_species.add(d.get("species", ""))
            if d.get("n_hits"):
                n_hit += 1
    if done_species:
        print(f"[p1 s{shard}] resuming, {len(done_species)} species already searched",
              file=sys.stderr, flush=True)
    i = 0
    while i < len(tg):
        r = tg[i]
        if r["species"] in done_species:
            i += 1
            continue
        q = build_query(r["search_name"], r["abbrevs"], r.get("common_names", ""))
        alias = [n.strip() for n in (r.get("common_names") or "").split("|") if n.strip()]
        alias += [a.strip() for a in (r["abbrevs"] or "").split(";") if a.strip()]
        alias.append(r["search_name"])
        alias = [a for a in dict.fromkeys(alias) if a]

        # Three orderings retrieve disjoint slices of the literature:
        #   ""               -> recent, highest relevance (most full text available)
        #   "CITED desc"     -> classic papers that define the transmission biology
        #   "P_PDATE_D asc"  -> oldest reports (1960s-1990s vector descriptions)
        # Union them, dropping preprints and anything not about this virus.
        seen, keep = set(), []
        for sort in ("", "CITED desc", "P_PDATE_D asc"):
            for h in epmc_search(q, page_size=per_query, sort=sort):
                k = h.get("doi") or h.get("pmid") or h.get("id")
                if not k or k in seen or PREPRINT_RE.match(h.get("doi", "") or ""):
                    continue
                seen.add(k)
                if paper_on_topic(alias, {"title": h.get("title", ""),
                                          "abstract": h.get("abstract") or ""}):
                    keep.append(h)
        # full-text-bearing papers first: those are the only ones we can mine
        keep.sort(key=lambda h: (0 if h.get("pmcid") else 1,
                                 -int(h.get("cited_by") or 0)))
        keep = keep[:MAX_KEEP]

        # An outage in the middle of this target's three queries means `keep` was built
        # against dead endpoints. Asking again is cheap; recording a fake silence is not.
        if net_tripped():
            print(f"[p1 s{shard}] outage at {i + 1}/{len(tg)}, discarding this partial "
                  f"result and waiting for the endpoints: {net_stats()}",
                  file=sys.stderr, flush=True)
            if not net_wait():
                print(f"[p1 s{shard}] STOPPED at {i}/{len(tg)}: still unreachable after "
                      f"30 min. Rows written so far are valid; the rest of this shard was "
                      f"NOT searched -- do not treat these absences as 'no literature'.",
                      file=sys.stderr, flush=True)
                sys.exit(3)
            print(f"[p1 s{shard}] network back, retrying {i + 1}/{len(tg)}",
                  file=sys.stderr, flush=True)
            continue

        if keep:
            n_hit += 1
        # Write even when nothing was found. If a searched-but-silent species is
        # indistinguishable from a species never looked at, "all 4,084 targets done"
        # is unverifiable -- and an empty row is the record that says we did ask.
        rec = {"species": r["species"], "family": r["family"],
               "genus": r["genus"], "taxid": r["taxid"],
               "search_name": r["search_name"],
               "abbrevs": r["abbrevs"],
               "common_names": r.get("common_names", ""),
               "lineage": "", "coverage": r["coverage"],
               "n_hits": len(keep), "hits": keep}
        with out.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        i += 1
        if i % 25 == 0:
            print(f"[p1 s{shard}] {i}/{len(tg)} hit={n_hit}", file=sys.stderr, flush=True)
    print(f"[p1 s{shard}] done {len(tg)} species, {n_hit} with usable hits -> {out}",
          file=sys.stderr)


def phase2(shard: int, nshards: int, max_papers: int) -> None:
    src = HITS / f"hits_{shard:02d}.jsonl"
    if not src.exists():
        print(f"[p2 s{shard}] missing {src}", file=sys.stderr)
        return
    CARDS.mkdir(exist_ok=True)
    out = CARDS / f"cards_{shard:02d}.jsonl"
    # Resume, don't restart: an outage several shards-in is worth minutes of rework, not
    # the whole shard. Species that already produced cards are skipped (a species that
    # legitimately produced none is simply re-read, and writing nothing is harmless).
    done_species = set()
    if out.exists():
        for line in out.open(encoding="utf-8", errors="replace"):
            try:
                done_species.add(json.loads(line).get("species", ""))
            except ValueError:
                continue
    n = len(done_species)
    with src.open(encoding="utf-8") as fh, out.open("a", encoding="utf-8") as w:
        for line in fh:
            rec = json.loads(line)
            if rec["species"] in done_species:
                continue
            alias = [n.strip() for n in (rec.get("common_names") or "").split("|") if n.strip()]
            alias += [a.strip() for a in (rec.get("abbrevs") or "").split(";") if a.strip()]
            alias.append(rec["search_name"])
            alias = [a for a in dict.fromkeys(alias) if a]
            made = 0
            cards = []
            for h in rec["hits"]:
                ft = epmc_fulltext(h["pmcid"]) if h.get("pmcid") else ""
                if not ft and not (h.get("abstract") or ""):
                    continue
                c = make_card(alias, h, ft)
                if not c:
                    continue
                c.update({"species": rec["species"], "genus": rec["genus"],
                          "family": rec["family"], "taxid": rec["taxid"],
                          "abbrevs": rec["abbrevs"], "coverage": rec["coverage"]})
                cards.append(c)
                made += 1
                if made >= max_papers:
                    break

            # An outage here means every remaining paper of this species looked like "no
            # full text", so the cards we did build are abstract-only for the wrong reason.
            # Drop them and wait rather than letting a degraded shard pass as finished.
            if net_tripped():
                print(f"[p2 s{shard}] outage at {rec['species']}, discarding its partial "
                      f"cards and waiting: {net_stats()}", file=sys.stderr, flush=True)
                if not net_wait():
                    print(f"[p2 s{shard}] STOPPED after {n} species: still unreachable after "
                          f"30 min. Cards written so far are valid -- this file must be "
                          f"re-mined for the species that never got their full texts.",
                          file=sys.stderr, flush=True)
                    sys.exit(3)
                print(f"[p2 s{shard}] network back, retrying {rec['species']}",
                      file=sys.stderr, flush=True)
                continue
            for c in cards:
                w.write(json.dumps(c, ensure_ascii=False) + "\n")
            if not made:
                # Mark the species as read even though it yielded nothing. Without this a
                # silent species is re-fetched on every round -- and the only way to tell
                # "looked, found no evidence" from "never looked" is to record the looking.
                # assemble.py ignores these (no vector_candidates, no evidence).
                w.write(json.dumps({"_no_card": True, "species": rec["species"],
                                    "n_hits": len(rec.get("hits") or []),
                                    "coverage": rec.get("coverage", "")},
                                   ensure_ascii=False) + "\n")
            w.flush()
            n += made
            done_species.add(rec["species"])
    print(f"[p2 s{shard}] {n} cards -> {out}", file=sys.stderr)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase1", action="store_true")
    ap.add_argument("--phase2", action="store_true")
    ap.add_argument("--shard", type=int, default=0)
    ap.add_argument("--nshards", type=int, default=1)
    ap.add_argument("--per-query", type=int, default=20)
    ap.add_argument("--max-papers", type=int, default=4)
    ap.add_argument("--family", default="")
    ap.add_argument("--fresh", action="store_true",
                    help="phase1: discard the existing hits file and re-search every "
                         "target (only when the query strategy itself changed)")
    a = ap.parse_args()
    if a.phase1:
        phase1(a.shard, a.nshards, a.per_query, a.family, a.fresh)
    if a.phase2:
        phase2(a.shard, a.nshards, a.max_papers)


if __name__ == "__main__":
    main()
