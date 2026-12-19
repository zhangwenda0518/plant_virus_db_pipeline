# -*- coding: utf-8 -*-
"""Independent re-verification of every row already merged into the live table.

These rows are published data now, so they get a second check that does NOT replay the
extraction path. For each merged row we go back to the real source text and ask:

  1. the DOI resolves at Crossref
  2. the Vector taxid is not a virus lineage
  3. the evidence sentence the miner recorded is still present in the paper (whitespace
     normalised) -- guards against cache drift / a sentence from another version
  4. that sentence names BOTH this virus (any literature alias) AND this vector -- a
     sentence attached to the wrong virus, or a vector that is really this paper's
     *recombinant expression vector*, would fail here even though the sentence exists

Papers with a PMCID are re-fetched as full text. The rest fall back to the Crossref
title plus the PubMed abstract and are marked `weak`, since we cannot re-check a
sentence we cannot see; `weak` is reported separately and never counted as a failure.

Run this AFTER the mining batch finishes: Crossref and Europe PMC both throttle, and a
concurrent batch turns real lookups into connection errors. `doi_check` distinguishes
those -- only an actual 404 / "not found" is a data problem, `http none` is us being
rate-limited and is retried with backoff.

Which rows are audited: the published supplement set, selected by IDENTITY --
`source_batch`/manifest hash, or a content set-diff against the baseline backup
(`supplement_index.select_supplement`). It used to be `rows[n_old:]` with `n_old` read
from the backup, i.e. a positional slice that breaks the moment anything else is
appended: that is why this same table was reported as 683 / 704 / 696 / 712 rows in
different runs. `--all` additionally re-checks the 1,375 legacy rows (off by default:
they predate the sentence-level extraction, so most of them have no evidence sentence to
re-check). Rows added by another batch (the coverage facts, `database_only`) are not
audited here on purpose -- their evidence is a database record, not a paper sentence, so
the sentence checks below would classify every one of them as "no source card".
"""
import csv
import glob
import html
import io
import json
import os
import re
import sys
import time

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from vipmine import (doi_check, doi_normalize, tax_get, epmc_fulltext,  # noqa: E402
                     has_name, alias_terms, GENUS_GUILD, GUILD_FAMILY, GUILD_WORD)
import vipmine as _vm  # noqa: E402
import supplement_index as S  # noqa: E402

LIVE = os.path.join(os.path.dirname(HERE), "virus_vector_host.tsv")
BAK = LIVE + ".bak_before_supplement"
OUT = os.path.join(HERE, "audit_published.json")
PROGRESS = os.path.join(HERE, "audit_published_progress.json")
UA = {"User-Agent": "Mozilla/5.0 (pvdb-audit)"}


def purge_transient_doi_cache(doi):
    """The batch shares vipmine's disk cache with this audit. When Crossref was
    rate-limited, a transient failure got written as a permanent `ok: false` -- and a
    cached failure is otherwise trusted forever. Drop those entries so the audit (and
    every later run) actually re-asks Crossref instead of inheriting our own throttling."""
    err = str((doi_check(doi) or {}).get("error") or "")
    if not err:
        return False
    if err.startswith("http none") or any(err.startswith("http " + c)
                                          for c in ("500", "502", "503", "504")):
        f = os.path.join(str(_vm.CACHE), "doi_" + re.sub(r"[^\w.-]", "_", doi) + ".json")
        if os.path.exists(f):
            os.remove(f)
            return True
    return False

# family -> the guild words that evidence sentences actually use. A row whose Vector is
# "Aphididae" is supported by a sentence saying "aphids", not one spelling the family.
FAMILY_GUILDS = {}
for _g, _f in GUILD_FAMILY.items():
    FAMILY_GUILDS.setdefault(_f, []).append(_g)


# Publishers set em/en dashes, curly quotes and non-breaking spaces where the miner saw
# plain ASCII. Comparing raw text makes a sentence that IS in the paper look "lost", so
# fold punctuation to ASCII before matching -- otherwise the audit deletes correct rows
# over typography.
_PUNCT = {
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-",
    "\u2015": "-", "\u2212": "-", "\u00a0": " ", "\u2009": " ", "\u200a": " ",
    "\u2002": " ", "\u2003": " ", "\u202f": " ", "\u2060": "", "\ufeff": "",
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u00ab": '"', "\u00bb": '"', "\u2032": "'", "\u2033": '"',
    "\u00ad": "", "\u02c6": "^", "\u2038": "_", "\u2026": "...",
}


def norm(s):
    s = html.unescape(s or "")
    for k, v in _PUNCT.items():
        s = s.replace(k, v)
    s = re.sub(r"\s+", " ", s).strip().lower()
    # Stripping the XML inline tags (<italic>Cauliflower</italic> mosaic virus) leaves the
    # surrounding whitespace behind, so the full text reads "genus potyvirus , infects"
    # and "aphid - borne" where the miner saw "potyvirus, infects" / "aphid-borne". Fold
    # space-before-punctuation and space-around-hyphen on BOTH sides of the comparison,
    # otherwise every in-line-tag boundary looks like a lost sentence.
    s = re.sub(r"\s+([,.;:!?)\]%])", r"\1", s)
    s = re.sub(r"([(\[])\s+", r"\1", s)
    s = re.sub(r"\s*-\s*", "-", s)
    return s


def robust_doi(doi):
    """doi_check, but a rate-limit / connection error is retried and never called a
    data failure. Returns (status, info): status in ok | notfound | unreachable."""
    for attempt in range(5):
        d = doi_check(doi)
        if d.get("ok"):
            return "ok", d
        err = str(d.get("error") or "")
        if "http 404" in err or "not" in err.lower() and "found" in err.lower():
            return "notfound", d
        if err.startswith("http "):  # 5xx / none -> throttled, back off
            time.sleep(3.0 * (attempt + 1))
            continue
        return "notfound", d
    return "unreachable", {"doi": doi}


def pubmed_abstract(doi):
    """Title plus abstract for a DOI via NCBI, used only when there is no PMCID.

    Europe PMC cannot be searched by DOI (0 hits for every form), so PubMed is the route.
    efetch returns the abstract as structured <AbstractText> sections; they are joined
    because the miner saw the abstract as one flowing string."""
    try:
        r = requests.get("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
                         params={"db": "pubmed", "term": "%s[doi]" % doi,
                                 "retmode": "json"}, headers=UA, timeout=40)
        ids = r.json()["esearchresult"].get("idlist") or []
        if not ids:
            return ""
        r2 = requests.get("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi",
                          params={"db": "pubmed", "id": ",".join(ids[:3]),
                                  "retmode": "xml"}, headers=UA, timeout=40)
        if r2.status_code != 200:
            return ""
        parts = re.findall(r"<AbstractText[^>]*>(.*?)</AbstractText>", r2.text, re.S)
        abs_txt = " ".join(re.sub(r"<[^>]+>", " ", p) for p in parts)
        titles = re.findall(r"<ArticleTitle[^>]*>(.*?)</ArticleTitle>", r2.text, re.S)
        title = re.sub(r"<[^>]+>", " ", titles[0]) if titles else ""
        return "%s\n%s" % (title, abs_txt)
    except Exception:
        return ""


def row_aliases(r, uni, cands=()):
    """Alias set for this row's virus.

    The live table stores ONE name (often the ICTV binomial, sometimes the vernacular),
    but the papers use abbreviations -- "ClYVV", "MYMIV", "PNRSV". The miner had those
    because it read the universe AND built `names`/`abbrevs` per card, so the audit must
    not use a narrower list than the extraction did, or every abbreviation-bearing
    sentence becomes a false "wrong virus" alarm. Hence: the card's own alias list first,
    then the universe keyed on whichever name the row carries.
    """
    names = []
    for c in cands:
        for n in (c.get("names") or []):
            if n:
                names.append(n)
        for a in (c.get("abbrevs") or "").split(";"):
            if a.strip():
                names.append(a.strip())
    sp = uni.get(r["Virus Name"], {})
    if not sp:  # the row may carry the vernacular while the universe is keyed by binomial
        for v, row in uni.items():
            if r["Virus Name"] in (row.get("common_names") or "").split("|"):
                sp = row
                break
    for n in (sp.get("common_names") or "").split("|"):
        if n.strip():
            names.append(n.strip())
    for a in (sp.get("abbrevs") or "").split(";"):
        if a.strip():
            names.append(a.strip())
    for n in (r["Virus Name"], r["Virus Genus"]):
        if n:
            names.append(n)
    seen, out = set(), []
    for n in names:
        k = n.lower()
        if k not in seen:
            seen.add(k)
            out.append(n)
    return out


def vector_terms(r):
    """Everything that counts as naming this row's vector in a sentence."""
    vec = r["Vector"].strip()
    fam = r["Vector Family"].strip()
    gen = r["Vector Genus"].strip()
    terms, words = [], []
    if vec:
        terms.append(vec)
        if " " in vec:
            terms.append(vec.split()[0])
    if gen:
        terms.append(gen)
    if fam:
        terms.append(fam)
    # a family-level row is evidenced by the vernacular, e.g. Aphididae -> "aphid"
    for g in FAMILY_GUILDS.get(fam, []) + FAMILY_GUILDS.get(gen, []):
        w = GUILD_WORD.get(g, "")
        if w:
            words.append(w)
    if not words and not terms:
        words.append(re.escape(vec))
    return terms, words


def sentence_has_vector(sent, terms, words):
    low = (sent or "").lower()
    if any(t.lower() in low for t in terms if t):
        return True
    for w in words:
        if re.search(r"\b(?:" + w + r")", low):
            return True
    return False


def load_card_index():
    """(species, doi) -> cards, and doi -> cards.

    The live table can name a virus by the vernacular while the card's `species` is the
    ICTV binomial, so the species key alone misses matches; the doi key is the fallback,
    narrowed below by the card's own `names` list.
    """
    idx = {}
    by_doi = {}
    for p in (glob.glob(os.path.join(HERE, "cards", "cards_*.jsonl")) +
              glob.glob(os.path.join(HERE, "hold_round1", "*.jsonl"))):
        for line in io.open(p, encoding="utf-8", errors="replace"):
            line = line.strip()
            if not line:
                continue
            try:
                c = json.loads(line)
            except ValueError:
                continue
            doi = (c.get("doi") or "").strip().lower()
            if not doi:
                continue
            idx.setdefault((c.get("species", "").lower(), doi), []).append(c)
            by_doi.setdefault(doi, []).append(c)
    return idx, by_doi


def main(limit=0, include_legacy=False, list_only=False):
    if not os.path.exists(BAK):
        sys.exit("no backup: cannot tell which rows are the supplement")
    header, rows = S.read_table(LIVE)
    _bh, bak = S.read_table(BAK)
    published, info = S.select_supplement(rows, header, bak)
    print("live %d rows / baseline backup %d rows / published set %d rows"
          % (len(rows), len(bak), len(published)))
    print("selection by marker %d / by manifest %d / by content set-diff %d"
          % (info["by_marker"], info["by_manifest"], info["by_diff"]))
    for w in info["disagree"]:
        print("  !! " + w)
    if list_only:
        by_status = {}
        for r in published:
            k = (r.get("evidence_status") or "").strip()
            by_status[k] = by_status.get(k, 0) + 1
        print("published set by evidence_status: %s"
              % ", ".join("%s=%d" % kv for kv in sorted(by_status.items())))
        return {}
    if include_legacy:
        added = rows
        print("mode --all: re-checking all %d rows (%d legacy included)"
              % (len(added), len(added) - len(published)))
    else:
        added = published
    if limit:
        added = added[:limit]
    print("verifying %d published supplement rows (%d base rows)"
          % (len(added), len(bak)))

    uni = {}
    up = os.path.join(HERE, "universe_project.tsv")
    if os.path.exists(up):
        for r in csv.DictReader(io.open(up, encoding="utf-8"), delimiter="\t"):
            uni[r["species"]] = r

    cards, cards_by_doi = load_card_index()
    print("card index entries: %d / by doi: %d" % (len(cards), len(cards_by_doi)))

    ft_cache = {}
    ok_doi = 0
    notfound, unreachable, fail_vector, lost, bad_bind = [], [], [], [], []
    verified = 0
    weak, no_card, lost_abs = [], [], []
    weak_ok = 0

    for i, r in enumerate(added, 1):
        doi = r["DOI for Validation Virus-Insect Relationships"].strip()
        virus = r["Virus Name"].strip()
        vec = r["Vector"].strip()
        vt = r["Vector TaxID"].strip()

        st, info = robust_doi(doi)
        if st == "ok":
            ok_doi += 1
        elif st == "notfound":
            notfound.append([virus, doi, info.get("error")])
            continue
        else:
            unreachable.append([virus, doi])

        if vt:
            t = tax_get(vt)
            if not t:
                fail_vector.append([virus, vec, vt, "taxid not found"])
            elif (t.get("lineage_list") or [""])[0] == "Viruses":
                fail_vector.append([virus, vec, vt, "vector is a virus"])

        cands = cards.get((virus.lower(), doi.lower()), [])
        if not cands:
            # An isolate-tagged name ("Okra enation leaf curl virus [India:Sonipat
            # EL14:2006]") is what NCBI returns for a strain taxid, while the card carries
            # the plain species name. Try the stripped form before giving up.
            base = re.sub(r"\s*\[[^\]]*\]\s*", "", virus).strip().lower()
            if base and base != virus.lower():
                cands = cards.get((base, doi.lower()), [])
                if not cands:
                    cands = [c for c in cards_by_doi.get(doi.lower(), [])
                             if base in [n.lower() for n in (c.get("names") or [])]
                             or base == (c.get("species") or "").lower()]
        if not cands:
            # same DOI, and this row's virus name appears in that card's alias list
            cands = [c for c in cards_by_doi.get(doi.lower(), [])
                     if virus.lower() in [n.lower() for n in (c.get("names") or [])]
                     or virus.lower() == (c.get("species") or "").lower()]
        if not cands:
            no_card.append([virus, doi])
            continue

        vterms = alias_terms(row_aliases(r, uni, cands))
        terms, words = vector_terms(r)
        pmcid = next((c.get("pmcid") for c in cands if c.get("pmcid")), "")

        if not pmcid:
            ab = pubmed_abstract(doi)
            hay = norm(info.get("title", "") + " " + ab)
            got_abstract = len(norm(ab)) > 200
            hits = [(c, ev) for c in cands for ev in (c.get("evidence") or [])
                    if sentence_has_vector(ev, terms, words)]
            if not hits:
                weak.append([virus, doi, "no PMCID and no vector-bearing evidence"])
                continue
            if not got_abstract:
                weak.append([virus, doi, "no abstract retrievable"])
                continue
            ok_ev = [ev for _c, ev in hits
                     if norm(ev) in hay and has_name(ev, vterms)]
            if ok_ev:
                weak_ok += 1
                continue
            named = [ev for _c, ev in hits if norm(ev) in hay]
            if named:
                bad_bind.append([virus, doi, "title/abstract level", named[0][:120]])
            else:
                lost_abs.append([virus, doi, "abstract", hits[0][1][:120]])
            continue

        if pmcid not in ft_cache:
            ft_cache[pmcid] = norm(epmc_fulltext(pmcid))
        ft = ft_cache[pmcid]
        if len(ft) < 200:
            weak.append([virus, doi, "full text unavailable for " + pmcid])
            continue

        checked = False
        present, absent, badname = [], [], []
        for c in cands:
            for ev in (c.get("evidence") or []):
                if not sentence_has_vector(ev, terms, words):
                    continue
                checked = True
                if norm(ev) in ft:
                    if has_name(ev, vterms):
                        present.append(ev)
                    else:
                        badname.append(ev)
                else:
                    absent.append(ev)
        # A row is verified by ANY recorded sentence that is in the paper and names both
        # this virus and this vector. Requiring the FIRST one to survive makes the audit
        # fail a correct row over one mangled sentence -- EPMC strips inline tags and can
        # leave "C<italic>owpea</italic>" as "c owpea", a space inside the word.
        if present:
            verified += 1
        elif badname:
            bad_bind.append([virus, doi, pmcid, badname[0][:120]])
        elif absent:
            lost.append([virus, doi, pmcid, absent[0][:120]])
        elif not checked:
            weak.append([virus, doi, "no evidence sentence names this vector"])

        if i % 50 == 0:
            print("  %d/%d ok=%d lost=%d bind=%d weak=%d nocard=%d pending=%d"
                  % (i, len(added), ok_doi, len(lost), len(bad_bind), len(weak),
                     len(no_card), len(unreachable)), flush=True)

    print("")
    print("=== RESULT (rows=%d) ===" % len(added))
    print("DOI ok                    : %d" % ok_doi)
    print("DOI NOT FOUND at Crossref : %d  <-- must be deleted" % len(notfound))
    for x in notfound[:25]:
        print("   ", x)
    print("DOI check pending (rate-limited, not data errors): %d" % len(unreachable))
    print("Vector taxon is a virus   : %d  <-- must be deleted" % len(fail_vector))
    for x in fail_vector[:25]:
        print("   ", x)
    print("Evidence sentence NOT in paper: %d  <-- must be deleted" % len(lost))
    for x in lost[:30]:
        print("   ", x)
    print("Evidence sentence NOT in abstract (no PMCID): %d  <-- must be reviewed"
          % len(lost_abs))
    for x in lost_abs[:25]:
        print("   ", x)
    print("Evidence does not name this virus: %d  <-- must be reviewed" % len(bad_bind))
    for x in bad_bind[:30]:
        print("   ", x)
    print("No source card found      : %d" % len(no_card))
    print("Weak check only           : %d" % len(weak))
    print("Verified in abstract      : %d" % weak_ok)
    print("Verified in full text     : %d" % verified)
    print("  => independently confirmed: %d / %d (%.0f%%)"
          % (verified + weak_ok, len(added),
             100.0 * (verified + weak_ok) / max(1, len(added))))

    json.dump({"checked": len(added), "doi_ok": ok_doi, "notfound": notfound,
               "unreachable": unreachable, "vector_fail": fail_vector,
               "lost_evidence": lost, "lost_abstract": lost_abs,
               "bad_binding": bad_bind, "no_card": no_card, "weak": weak,
               "verified_fulltext": verified, "verified_abstract": weak_ok,
               "selection": {"mode": "all" if include_legacy else "published",
                             "live_rows": len(rows), "baseline_rows": len(bak),
                             "published_rows": len(published),
                             "by_marker": info["by_marker"],
                             "by_manifest": info["by_manifest"],
                             "by_diff": info["by_diff"]}},
              io.open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("-> %s" % OUT)
    return {"notfound": notfound, "vector_fail": fail_vector,
            "lost_evidence": lost, "bad_binding": bad_bind}


if __name__ == "__main__":
    argv = sys.argv[1:]
    flags = {a for a in argv if a.startswith("--")}
    nums = [a for a in argv if not a.startswith("--")]
    main(int(nums[0]) if nums else 0,
         include_legacy="--all" in flags,
         list_only="--list" in flags)

