# -*- coding: utf-8 -*-
"""VIP-DB literature supplement -- consolidated mining + validation toolkit.

Two hard requirements drive every design choice here:
  1. every emitted record must be traceable to a peer-reviewed paper with a DOI;
  2. a record may be incomplete, but it must never be WRONG -- so the miner only
     retrieves and compresses, and a separate validator rejects anything whose
     virus / vector / host does not resolve in NCBI Taxonomy.

Subcommands
    mine      targets.tsv -> cards/*.jsonl   (evidence cards, one per virus+paper)
    taxon     resolve a name/taxid -> classification (plant/insect/...)
    doi       validate a DOI against Crossref
    proof     validate a hand-curated TSV shard end to end
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
CACHE = HERE / "cache"
CARDS = HERE / "cards"

UA = {"User-Agent": "plant-virus-db-supplement/1.0 (academic curation)"}

# ── VIP-DB controlled vocabulary (verbatim from virus_vector_host.tsv) ───────
TM_NONPERSIST = "Non-Persistent Transmission"
TM_SEMIPERSIST = "Non-Circulative, Semi-Persistent Transmission"
TM_PERSIST_NONPROP = "Circulative, Persistent Non-Propagative Transmission"
TM_PERSIST_PROP = "Circulative, Persistent-Propagative Transmission"
TM_PERSIST_CIRC = "Persistent, circulative"
TM_NA = "NA"
TM_VALUES = [TM_NONPERSIST, TM_SEMIPERSIST, TM_PERSIST_NONPROP,
             TM_PERSIST_PROP, TM_PERSIST_CIRC, TM_NA]

VIPDB_COLS = [
    "Virus Family", "Virus Genus", "Virus Name", "Virus TaxID", "Vector Order",
    "Vector Family", "Vector Genus", "Vector", "Vector TaxID", "Virus Host",
    "Host TaxID", "DOI for Validation Virus-Insect Relationships",
    "Virus Transmission Mode", "DOI for Validation Virus Transmission Mode", "Lineage",
]

# ── rate limiting / cache ───────────────────────────────────────────────────
_lock = threading.Lock()
_last = {"ncbi": 0.0, "epmc": 0.0, "crossref": 0.0}
GAP = {"ncbi": 0.36, "epmc": 0.10, "crossref": 0.10}


def _throttle(ch: str) -> None:
    with _lock:
        w = GAP[ch] - (time.time() - _last[ch])
        if w > 0:
            time.sleep(w)
        _last[ch] = time.time()


def _cpath(key: str) -> Path:
    return CACHE / (re.sub(r"[^A-Za-z0-9._-]", "_", key)[:180] + ".json")


def _cget(key: str):
    p = _cpath(key)
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None


def _cput(key: str, val) -> None:
    CACHE.mkdir(exist_ok=True)
    try:
        _cpath(key).write_text(json.dumps(val, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


NET = {"ok": 0, "fail": 0}
# Circuit breaker. A request that exhausts its retries is almost always being rate-limited
# or cut off by the network, not evidence that the literature is silent. Left unchecked the
# run keeps going and quietly records zero-hit results for every remaining species -- which
# is how 426 queries and 641 full texts got poisoned at once. `net_tripped()` is consulted
# between targets so a phase stops and says so instead of finishing a shard of nothing.
#
# The trigger is a streak that is BOTH long and *sustained in wall-clock time*. This campus
# network resets every outbound TLS connection for a minute or two at a stretch (10054 on
# NCBI, EPMC, Crossref, OpenAlex at the same instant). Those blips are survivable: `_get`
# backs off long enough to ride them out. Tripping on a fast streak would abort a shard for
# an outage that would have passed 60 seconds later, and since --redump rewrites the shard
# file, that is real work destroyed.
_streak_floor = 8
_net_lock = threading.Lock()
_fail_streak = [0]
_streak_since = [0.0]
_last_ok = [0.0]


def net_healthy(window_s: float = 120.0) -> bool:
    """True when some request has succeeded recently, i.e. a 500 is about the document.

    EPMC answers 500 (not 404) for PMCIDs that carry no open-access full text, so a 500
    alone cannot distinguish "this paper has no XML" from "the API is on fire". Recent
    success on any channel is the discriminator: during a real outage nothing succeeds.
    """
    with _net_lock:
        return _last_ok[0] > 0.0 and (time.time() - _last_ok[0]) < window_s


def net_tripped(threshold: int = _streak_floor, min_seconds: float = 90.0) -> bool:
    with _net_lock:
        if _fail_streak[0] < threshold:
            return False
        return (time.time() - _streak_since[0]) >= min_seconds


def net_stats() -> dict:
    with _net_lock:
        out = dict(NET)
        out["streak"] = _fail_streak[0]
        out["streak_s"] = round(time.time() - _streak_since[0], 1) if _fail_streak[0] else 0.0
        return out


def _mark_get(ok: bool) -> None:
    with _net_lock:
        NET["ok" if ok else "fail"] += 1
        if ok:
            _fail_streak[0] = 0
            _streak_since[0] = 0.0
            _last_ok[0] = time.time()
        else:
            if _fail_streak[0] == 0:
                _streak_since[0] = time.time()
            _fail_streak[0] += 1


def net_reset() -> None:
    with _net_lock:
        _fail_streak[0] = 0
        _streak_since[0] = 0.0


def net_wait(timeout_s: float = 1800.0, probe_every: float = 30.0) -> bool:
    """Block until the endpoints answer again, then return True (False on give-up).

    Aborting a phase and relaunching it is the wrong response to a network that comes back
    in two minutes: --redump rewrites the shard file, so the work already done in it is
    thrown away, and a fresh process has to re-query everything. Waiting costs the outage
    and nothing else. The probe is one tiny real request, so it tests the path we care
    about rather than assuming port 443 means the route works.
    """
    t0 = time.time()
    net_reset()
    while time.time() - t0 < timeout_s:
        time.sleep(probe_every)
        try:
            r = requests.get(NCBI + "esummary.fcgi",
                             params={"db": "taxonomy", "id": "10641", "retmode": "json"},
                             headers=UA, timeout=25)
            if r.status_code == 200:
                net_reset()
                return True
        except requests.RequestException:
            pass
    return False


def _get(url: str, params=None, ch: str = "epmc", tries: int = 6, timeout: int = 40):
    import random

    def wait(attempt):
        # Backoff must outlast the throttling window, not merely a single 429: 8,16,32,60,60
        # with jitter rides out a ~2 minute reset instead of converting it into a failure.
        # A short backoff is what made every retry land inside the outage and waste a shard.
        time.sleep(min(60.0, 8.0 * (2 ** attempt)) * (0.75 + 0.5 * random.random()))

    for i in range(tries):
        _throttle(ch)
        try:
            r = requests.get(url, params=params, headers=UA, timeout=timeout)
            if r.status_code == 200:
                _mark_get(True)
                return r
            if r.status_code in (429, 500, 502, 503, 504):
                wait(i)
                continue
            _mark_get(True)  # a clean 404 is an answer, not an outage
            return r
        except requests.RequestException:
            wait(i)
    _mark_get(False)
    return None


# ── NCBI taxonomy ──────────────────────────────────────────────────────────
NCBI = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"


def tax_get(taxid: str) -> dict | None:
    key = "tax:" + str(taxid)
    c = _cget(key)
    if c is not None:
        return c or None
    r = _get(NCBI + "efetch.fcgi", {"db": "taxonomy", "id": taxid, "retmode": "xml"},
             ch="ncbi")
    if r is None:
        # transport failure, not a verdict on the taxid -- caching {} here would make this
        # taxid permanently unresolvable and every row that needs it get rejected
        return None
    out = None
    if r is not None and r.status_code == 200 and "<Taxon>" in r.text:
        try:
            t = ET.fromstring(r.text).find(".//Taxon")
        except ET.ParseError:
            t = None
        if t is not None:
            ranks = {}
            for x in t.findall("./LineageEx/Taxon"):
                rk = (x.findtext("Rank") or "").strip()
                nm = (x.findtext("ScientificName") or "").strip()
                if rk and nm:
                    ranks[rk] = nm
            out = {
                "taxid": str(taxid),
                "name": (t.findtext("ScientificName") or "").strip(),
                "rank": (t.findtext("Rank") or "").strip(),
                "lineage": (t.findtext("Lineage") or "").strip(),
                "division": (t.findtext("Division") or "").strip(),
                "ranks": ranks,
            }
            for k in ("kingdom", "phylum", "class", "order", "family", "genus"):
                out[k] = ranks.get(k, "")
            lin = [x.strip() for x in out["lineage"].split(";") if x.strip()]
            out["lineage_list"] = lin
            if not out["family"]:
                for nm in reversed(lin):
                    if nm.endswith("aceae") or nm.endswith("idae"):
                        out["family"] = nm
                        break
            if not out["order"]:
                for nm in reversed(lin):
                    if nm.endswith("ales") or nm.endswith("ida") or nm.endswith("morpha"):
                        out["order"] = nm
                        break
    _cput(key, out or {})
    return out


def tax_search(name: str) -> list[str]:
    key = "ts:" + name
    c = _cget(key)
    if c is not None:
        return c
    ids: list[str] = []
    for term in (f'"{name}"', name):
        r = _get(NCBI + "esearch.fcgi",
                 {"db": "taxonomy", "term": term, "retmode": "json", "retmax": 6},
                 ch="ncbi")
        if r is None:
            return []  # transport failure: do not cache "this name has no taxon"
        if r.status_code == 200:
            try:
                ids = r.json().get("esearchresult", {}).get("idlist", []) or []
            except Exception:
                ids = []
        if ids:
            break
    _cput(key, ids)
    return ids


def tax_lookup(name: str = "", taxid: str = "") -> dict | None:
    rec = tax_get(str(taxid).strip()) if taxid else None
    if rec is None and name:
        ids = tax_search(name.strip())
        if ids:
            rec = tax_get(ids[0])
    return rec


def classify(rec: dict | None) -> str:
    if not rec:
        return "unknown"
    lin = " ".join(rec.get("lineage_list") or []) + " " + (rec.get("name") or "")
    if "Viridiplantae" in lin or "Streptophyta" in lin or "Embryophyta" in lin:
        return "plant"
    if any(k in lin for k in ("Insecta", "Hexapoda", "Entognatha", "Collembola")):
        return "insect"
    if "Arachnida" in lin or "Acari" in lin:
        return "arachnid"
    if any(k in lin for k in ("Nematoda",)):
        return "nematode"
    if any(k in lin for k in ("Fungi", "Ascomycota", "Basidiomycota", "Oomycota",
                              "Plasmodiophoromycetes", "Olpidiomycetes")):
        return "fungus"
    if "Viruses" in lin or re.search(r"\bvirus\b", (rec.get("name") or ""), re.I):
        return "virus"
    return "other"


# ── Crossref ───────────────────────────────────────────────────────────────
def doi_normalize(s: str) -> str:
    s = (s or "").strip()
    s = re.sub(r"^https?://(dx\.)?doi\.org/", "", s, flags=re.I)
    s = re.sub(r"^doi:\s*", "", s, flags=re.I)
    return s.strip().rstrip(".,;)")


def doi_check(doi: str) -> dict:
    d = doi_normalize(doi)
    if not d:
        return {"ok": False, "error": "empty"}
    key = "doi:" + d
    c = _cget(key)
    if c is not None:
        return c
    r = _get("https://api.crossref.org/works/" + requests.utils.quote(d), ch="crossref")
    out = {"ok": False, "doi": d}
    if r is not None and r.status_code == 200:
        try:
            m = r.json()["message"]
            out.update({
                "ok": True,
                "title": (m.get("title") or [""])[0],
                "journal": (m.get("container-title") or [""])[0],
                "year": (m.get("issued", {}).get("date-parts", [[None]])[0] or [None])[0],
                "type": m.get("type", ""),
            })
        except Exception:
            out["error"] = "parse"
    else:
        out["error"] = "http %s" % (r.status_code if r is not None else "none")
    if r is None:
        # never persist a transport failure as a permanent "DOI is invalid"; it would hide
        # a real, resolvable DOI from every later run including the published-row audit
        return out
    _cput(key, out)
    return out


# ── Europe PMC ─────────────────────────────────────────────────────────────
EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/"


def epmc_search(query: str, page_size: int = 25, sort: str = "") -> list[dict]:
    key = f"e:{page_size}:{sort}:{query}"
    c = _cget(key)
    if c is not None:
        return c
    params = {"query": query, "format": "json", "pageSize": page_size,
              "resultType": "core"}
    if sort:
        params["sort"] = sort
    r = _get(EPMC + "search", params, ch="epmc")
    if r is None or r.status_code != 200:
        # A transport failure is not a fact about the literature. Caching the empty list
        # would make this query permanently return nothing and silently retire the species;
        # an outage while several workers run poisons hundreds of entries at once.
        return []
    try:
        hits = r.json().get("resultList", {}).get("result", []) or []
    except Exception:
        hits = []
    slim = []
    for h in hits:
        slim.append({
            "id": h.get("id", ""), "pmid": h.get("pmid", ""),
            "pmcid": h.get("pmcid", ""),
            "doi": doi_normalize(h.get("doi", "")),
            "title": (h.get("title") or "").strip().rstrip("."),
            "journal": (h.get("journalInfo", {}) or {}).get("journal", {}).get("title", ""),
            "year": h.get("pubYear", ""),
            "authors": h.get("authorString", ""),
            "abstract": re.sub(r"<[^>]+>", " ", h.get("abstractText") or "").strip(),
            "pubtype": (h.get("pubTypeList", {}) or {}).get("pubType", []),
        })
    _cput(key, slim)
    return slim


def epmc_fulltext(pmcid: str) -> str:
    if not pmcid:
        return ""
    key = "ft:" + pmcid
    c = _cget(key)
    if c is not None:
        return c.get("text", "")
    # `_get` retries 5xx six times with exponential backoff because it also serves the
    # search and taxonomy channels, where a 5xx really is a transient outage. The
    # full-text endpoint behaves differently: EPMC answers **500** for PMCIDs that hold
    # no open-access XML (measured on 12 random uncached ids: 8 returned 200 with JATS,
    # 4 returned 500 with a JSON error body). Letting the stock chain handle those burns
    # ~176 s of backoff per paper and still yields nothing, and because the verdict was
    # never cached the same paper was re-tried for every species citing it, every round.
    # Two short attempts, then decide from the status code.
    healthy_before = net_healthy()
    r = None
    for attempt in range(2):
        _throttle("epmc")
        try:
            r = requests.get(f"{EPMC}{pmcid}/fullTextXML", headers=UA, timeout=40)
            break
        except requests.RequestException:
            r = None
            if attempt == 0:
                time.sleep(2.0)
    if r is None:
        _mark_get(False)
        return ""  # transport failure: says nothing about the paper
    _mark_get(True)  # the server answered, whatever it said
    if r.status_code == 200 and r.text.lstrip().startswith("<"):
        raw = re.sub(r"<ref-list.*?</ref-list>", " ", r.text, flags=re.S)
        raw = re.sub(r"<(table-wrap|table|fig)\b.*?</\1>", " ", raw, flags=re.S)
        raw = re.sub(r"<[^>]+>", " ", raw)
        txt = re.sub(r"\s+", " ", raw).strip()
        _cput(key, {"text": txt})
        return txt
    if r.status_code == 404 or (r.status_code >= 500 and healthy_before):
        # 404 is EPMC's ordinary "no open-access full text". A 5xx *while other traffic
        # was succeeding* is the same verdict in disguise. Both are facts about the
        # paper rather than about transport, so remember them: a review cited by twenty
        # species would otherwise be re-requested twenty times.
        # When the network is unhealthy a 5xx stays uncached -- an outage must never be
        # written down as "this paper has no full text".
        _cput(key, {"text": "", "no_fulltext": True, "http": r.status_code})
        return ""
    # 200-but-not-XML or 5xx during an outage: no verdict, retry next time
    return ""


# ── evidence selection ─────────────────────────────────────────────────────
VECTOR_TAXA = [
    r"aphid", r"Aphididae", r"Aphis\b", r"Myzus", r"Rhopalosiphum", r"Macrosiphum",
    r"Acyrthosiphon", r"Schizaphis", r"Sitobion", r"Aulacorthum", r"Brevicoryne",
    r"Diuraphis", r"Cavariella", r"Phorodon", r"Hyalopterus", r"Therioaphis",
    r"whitefl", r"Aleyrodidae", r"Bemisia", r"Trialeurodes", r"Aleurodicus",
    r"thrips", r"Thripidae", r"Frankliniella", r"Scirtothrips", r"Anaphothrips",
    r"leafhopper", r"Cicadellidae", r"Nephotettix", r"Empoasca", r"Circulifer",
    r"Macrosteles", r"Psammotettix", r"Recilia", r"Graminella", r"Homalodisca",
    r"Cicadulina", r"Orosius", r"Agallia",
    r"planthopper", r"Delphacidae", r"Laodelphax", r"Nilaparvata", r"Sogatella",
    r"Peregrinus", r"Tagosodes", r"Delphacodes",
    r"treehopper", r"Membracidae", r"Micrutalis", r"Spissistilus",
    r"psyllid", r"Psyllidae", r"Triozidae", r"Bactericera", r"Cacopsylla",
    r"Diaphorina", r"Trioza",
    r"mealybug", r"Pseudococcidae", r"Planococcus", r"Pseudococcus", r"Phenacoccus",
    r"Ferrisia",
    r"beetle", r"Coleoptera", r"Chrysomelidae", r"Curculionidae", r"Acalymma",
    r"Diabrotica", r"Epilachna", r"Henosepilachna", r"Cerotoma", r"Oulema",
    r"Chaetocnema", r"Popillia",
    r"mite", r"Eriophyidae", r"Aceria", r"Brevipalpus", r"Tenuipalpidae",
    r"Tetranychus", r"eriophyid", r"Vasates", r"Phyllocoptes", r"Abacarus",
    r"nematode", r"Xiphinema", r"Longidorus", r"Paratrichodorus", r"Trichodorus",
    r"Paralongidorus",
    r"Olpidium", r"Polymyxa", r"Spongospora", r"Synchytrium", r"Physoderma",
    r"seed[- ]borne", r"seed transmission", r"pollen",
]
VECTOR_RE = re.compile("|".join(VECTOR_TAXA), re.I)
FAKE_VECTOR_RE = re.compile(
    r"\b(plasmid|expression vector|cloning vector|bait|binary vector|gateway|"
    r"shuttle vector|agroinfiltration|T-DNA|RNAi|hairpin|silencing|construct|"
    r"recombinant vector|viral vector|VIGS)\b", re.I)
TRANS_RE = re.compile(
    r"transmi|vector|acquir|inoculat|spread|transmissib|persistent|circulative|"
    r"propagative|stylet|retention|latent period", re.I)
TM_RE = re.compile(
    r"non[- ]?persistent|nonpersistent|semi[- ]?persistent|semipersistent|"
    r"persistent|circulative|propagative|stylet[- ]borne", re.I)
HOST_RE = re.compile(
    r"host range|natural host|new host|reservoir|weed host|alternate host|"
    r"experimental host|susceptib|infect", re.I)
SENT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z(\[])")
PREPRINT_RE = re.compile(r"^10\.(21203/rs|1101/|22541/|20944/preprints|2139/ssrn|"
                         r"31219/osf|36227/techrxiv)", re.I)

# Genera whose "Genus species" binomials we trust enough to send to taxonomy
VECTOR_GENERA = [
    "Aphis", "Myzus", "Rhopalosiphum", "Macrosiphum", "Acyrthosiphon", "Schizaphis",
    "Sitobion", "Aulacorthum", "Brevicoryne", "Diuraphis", "Cavariella", "Phorodon",
    "Hyalopterus", "Therioaphis", "Lipaphis", "Myzaphis", "Chaetosiphon",
    "Amphorophora", "Nasonovia", "Uroleucon", "Metopolophium", "Anuraphis",
    "Toxoptera", "Brachycaudus", "Cryptomyzus", "Dysaphis", "Longicaudus",
    "Megoura", "Rhopalomyzus", "Illinoia", "Wahlgreniella",
    "Bemisia", "Trialeurodes", "Aleurodicus", "Aleurocanthus", "Aleurothrixus",
    "Dialeurodes", "Parabemisia", "Pealius", "Siphoninus",
    "Frankliniella", "Scirtothrips", "Anaphothrips", "Thrips", "Microcephalothrips",
    "Echinothrips", "Hercinothrips", "Caliothrips",
    "Nephotettix", "Empoasca", "Circulifer", "Macrosteles", "Psammotettix",
    "Recilia", "Graminella", "Homalodisca", "Cicadulina", "Orosius", "Agallia",
    "Nesoclutha", "Austroagallia", "Exitianus", "Balclutha", "Cofana",
    "Cicadella", "Draeculacephala", "Aphrodes", "Euscelidius", "Zygina", "Arboridia",
    "Laodelphax", "Nilaparvata", "Sogatella", "Peregrinus", "Tagosodes",
    "Delphacodes", "Toyama", "Unkanodes", "Terthron", "Metadelphax",
    "Perkinsiella", "Saccharosydne",
    "Micrutalis", "Spissistilus", "Umbonia", "Entylia",
    "Bactericera", "Cacopsylla", "Diaphorina", "Trioza", "Paratrioza",
    "Planococcus", "Pseudococcus", "Phenacoccus", "Ferrisia", "Maconellicoccus",
    "Paracoccus", "Dysmicoccus", "Nipaecoccus", "Rastrococcus", "Saccharicoccus",
    "Acalymma", "Diabrotica", "Epilachna", "Henosepilachna", "Cerotoma", "Oulema",
    "Chaetocnema", "Popillia", "Systena", "Phyllotreta",
    "Colaspis", "Leptinotarsa", "Psylliodes", "Epitrix",
    "Aceria", "Brevipalpus", "Tetranychus", "Vasates", "Phyllocoptes", "Abacarus",
    "Calacarus", "Retracrus", "Eotetranychus",
    "Eriophyes", "Colomerus", "Cecidophyopsis", "Aculops", "Aculus",
    "Epitrimerus", "Calepitrimerus",
    "Tenuipalpus", "Cenopalpus",
    "Xiphinema", "Longidorus", "Paratrichodorus", "Trichodorus", "Paralongidorus",
    "Xiphinemella", "Nanidorus",
    "Olpidium", "Polymyxa", "Spongospora", "Synchytrium", "Physoderma",
]
# The epithet slot must not swallow taxonomic filler words: 'Xiphinema genus',
# 'Aphis spp' and 'Bemisia species' are not species names and would turn into
# fabricated vectors downstream. Ordinary English words that follow a genus name in
# prose ('Thrips transmission', 'Thrips required') must be rejected the same way --
# 'Thrips' is both a genus and the plural common noun, so it is the worst offender.
_EPITHET_STOP = (
    r"genus|species|spp|sp|subsp|isolate|strain|population|complex|"
    r"group|clade|lineage|sensus|cf|aff|nr|nov|"
    r"transmission|transmitted|transmit|vector|vectors|required|feeding|"
    r"which|that|were|was|are|is|and|or|of|in|on|to|from|with|by|for|as|at|"
    r"have|has|had|can|could|may|might|will|would|show|shows|showed|"
    r"infestation|damage|control|management|resistance|susceptibility")

# A genus whose name is also an ordinary English word needs its epithets checked
# against a whitelist, a blacklist cannot enumerate every possible following word.
# 'Thrips' is the only such genus in the vector list.
COMMON_WORD_GENERA = {"Thrips": {
    "tabaci", "palmi", "imaginis", "simulans", "nigropilosus", "major", "flavus",
    "australis", "obscuratus", "parvispinus", "setosus", "hawaiiensis", "brevicornis",
}}
VECTOR_BINOMIAL_RE = re.compile(
    r"\b(?P<genus>" + "|".join(VECTOR_GENERA) + r")\s+"
    r"(?!(" + _EPITHET_STOP + r")\b)(?P<epi>[a-z][a-z\-]{3,})\b", re.I)
OLPIDIUM_ETC_RE = re.compile(
    r"\b(?P<genus>Olpidium|Polymyxa|Spongospora)\s+"
    r"(?!(" + _EPITHET_STOP + r")\b)(?P<epi>[a-z]{4,})\b", re.I)

# Literature uses a hyphen family, not just ASCII '-'. Copy-pasted PDF text is full of
# U+2010 HYPHEN, U+2011 NON-BREAKING HYPHEN and U+2013 EN DASH: 'non‐persistent manner'
# failed to match a plain [- ] class and the mode was silently dropped.
_HY = r"[\-\u2010\u2011\u2012\u2013\u2014 ]?"
MODE_PATTERNS = [
    # order matters: most specific / most-negated forms first, first match wins
    (re.compile(r"non" + _HY + r"circulative,?\s*semi" + _HY + r"persistent|"
                r"semi" + _HY + r"persistent|semipersistent", re.I), TM_SEMIPERSIST),
    # 'stylet-borne' is the classical synonym of non-persistent for aphid vectors
    (re.compile(r"non" + _HY + r"persistent|nonpersistent|stylet[- ]borne", re.I),
     TM_NONPERSIST),
    # 'non-persistently aphid-borne' / 'non-persistently transmitted' put the mode in an
    # adverb, which the noun forms above never reach.
    (re.compile(r"non" + _HY + r"persistently", re.I), TM_NONPERSIST),
    (re.compile(r"(?<!non[- ])circulative[^.;]{0,40}?non" + _HY + r"propagative", re.I),
     TM_PERSIST_NONPROP),
    (re.compile(r"(?<!non[- ])circulative[^.;]{0,40}?(?<!non[- ])propagative", re.I),
     TM_PERSIST_PROP),
    # Reoviridae/Rhabdoviridae papers routinely write 'persistent propagative' or
    # 'persistently propagative' without the word 'circulative' (SRBSDV, RYSV, MYSV).
    # That is the same biology as the circulative-propagative value.
    (re.compile(r"(?<!non[- ])persistent(?:ly)?\s+propagative|"
                r"(?<!non[- ])propagative\s+(?:and\s+)?persistent(?:ly)?", re.I),
     TM_PERSIST_PROP),
    # A bare 'persistent manner' / 'persistently transmitted' with no 'circulative' and
    # no 'propagative' cannot be split into the two VIP-DB persistent categories, but it
    # is unambiguously persistent, which is exactly the existing 'Persistent, circulative'
    # value. 'persistently infected plants' is excluded by mode_from's transmi* guard.
    (re.compile(r"persistent(?:ly)?\s+(?:manner|way|fashion)|"
                r"persistent(?:ly)?\s+transmitted|"
                r"(?:transmitted|transmit|transmission)[^.;]{0,30}?persistent(?:ly)?(?!\s+(?:infect|plant|seed))",
                re.I), TM_PERSIST_CIRC),
]
# A nematode vector changes what 'non-persistent' means: nematodes retain nepoviruses for
# weeks to years, so the insect stylet-borne frame does not apply. Applying it would
# silently write a wrong transmission mode, so we refuse to label these.
# Fungi are deliberately NOT in this list: Olpidium/Polymyxa transmit via zoospores that
# acquire virions in situ (in vitro acquisition), which genuinely is a non-persistent
# relationship the literature labels as such -- blanket-blocking it would lose real data.
NEMATODE_VECTOR_RE = re.compile(
    r"nematode|Xiphinema|Longidorus|Paratrichodorus|Trichodorus|Paralongidorus", re.I)
SOIL_VECTOR_RE = re.compile(
    r"nematode|Xiphinema|Longidorus|Paratrichodorus|Trichodorus|Paralongidorus|"
    r"Olpidium|Polymyxa|Spongospora|Synchytrium|soil[- ]borne|soilborne", re.I)


def real_vector(sent: str) -> str:
    m = VECTOR_RE.search(sent or "")
    if not m:
        return ""
    if FAKE_VECTOR_RE.search(sent) and not re.search(
            r"aphid|whitefl|thrip|leafhopper|planthopper|psyllid|mealybug|beetle|"
            r"mite|nematode|Olpidium|Polymyxa|Spongospora", sent, re.I):
        return ""
    return m.group(0)


def vector_binomials(sent: str) -> list[str]:
    """Concrete 'Genus species' vector names in a sentence (validated later)."""
    out = []
    for rx in (VECTOR_BINOMIAL_RE, OLPIDIUM_ETC_RE):
        for m in rx.finditer(sent or ""):
            g, e = m.group("genus"), m.group("epi")
            gname = f"{g[0].upper()}{g[1:].lower()}"
            ename = e.lower()
            allow = COMMON_WORD_GENERA.get(gname)
            if allow is not None and ename not in allow:
                continue
            name = f"{gname} {ename}"
            if name not in out:
                out.append(name)
    return out


def mode_from(sent: str) -> str:
    """Map text to a VIP-DB transmission-mode value; never guess when ambiguous.

    Excludes the nematode case: the literature says nepoviruses are 'non-persistently
    transmitted by nematodes', which in the insect vocabulary would read as
    'Non-Persistent Transmission' but biologically is a long-retention relationship.
    Uncertainty is recorded as blank rather than as a wrong label. Fungal vectors are
    not excluded, because zoospore-mediated acquisition really is non-persistent.
    """
    if NEMATODE_VECTOR_RE.search(sent or ""):
        return ""
    # 'persistent' alone is not a mode: retention assays, seed persistence and
    # 'persistently infected plants' all use the word without describing transmission.
    # Require it to sit next to 'transmi*' before it can mean anything.
    # 'non-persistent*' is exempt: it is a term of art for a transmission mode that can
    # legitimately appear in an appositive ('a non-persistent virus', 'non-persistently
    # aphid-borne'), and it cannot be confused with seed or infection persistence.
    # 'persistent(ly) propagative' is exempt for the same reason: 'propagative' only
    # exists inside the transmission-mode vocabulary.
    positive_persist = re.search(
        r"(?<!non[- ])(?<!non\u2010)(?<!non)persistent", sent or "", re.I)
    if positive_persist and not re.search(
            r"transmi|propagative", sent or "", re.I):
        return ""
    for rx, val in MODE_PATTERNS:
        if rx.search(sent or ""):
            return val
    return ""


def sents(text: str) -> list[str]:
    if not text:
        return []
    return [s.strip() for s in SENT_RE.split(re.sub(r"\s+", " ", text))
            if len(s.strip()) > 30]


def alias_terms(names: list[str]) -> list[tuple[bool, str]]:
    """(case_sensitive, term) pairs. Long common names match case-insensitively;
    short abbreviations must match as whole words in original case (SCMV != scmv)."""
    out: list[tuple[bool, str]] = []
    for n in names:
        n = re.sub(r"\s*[\[(][^\])]*[\])]\s*$", "", (n or "")).strip()
        if not n:
            continue
        compact = re.sub(r"[^A-Za-z0-9]", "", n)
        if len(compact) >= 6:
            out.append((False, n))
        elif len(compact) >= 3:
            out.append((True, compact))
    # longest first so 'Sugarcane mosaic virus' wins over 'Sugarcane mosaic'
    out.sort(key=lambda x: -len(x[1]))
    return out


_KNOWN_NAMES: set[str] | None = None
_LONGER: dict[str, list[str]] = {}


def _known_names() -> set[str]:
    """Every virus name the project's own catalogue knows, used only to detect when a
    matched name is really a fragment of a longer one."""
    global _KNOWN_NAMES
    if _KNOWN_NAMES is None:
        names: set[str] = set()
        p = HERE / "universe_project.tsv"
        if p.exists():
            with p.open(encoding="utf-8") as fh:
                for row in csv.DictReader(fh, delimiter="\t"):
                    for col in ("species", "search_name"):
                        v = (row.get(col) or "").strip()
                        if v:
                            names.add(v)
                    for v in re.split(r"[|;]", row.get("common_names") or ""):
                        v = v.strip()
                        if 8 < len(v) < 60:
                            names.add(v)
        _KNOWN_NAMES = names
    return _KNOWN_NAMES


def longer_names(term: str) -> list[str]:
    """Catalogue names that merely CONTAIN `term` -- "wheat yellow mosaic virus" for
    "Yellow mosaic virus". A paper about the longer virus must not be read as naming the
    shorter one; that is how a ZYMV sentence put aphids on "Yellow mosaic virus"."""
    key = term.lower().strip()
    hit = _LONGER.get(key)
    if hit is None:
        if len(key) < 8:
            hit = []
        else:
            hit = [n for n in _known_names() if key in n.lower() and n.lower() != key]
            hit.sort(key=len, reverse=True)
        _LONGER[key] = hit
    return hit


def strip_longer(s: str, term: str) -> str:
    for other in longer_names(term):
        s = re.sub(re.escape(other), " ", s, flags=re.I)
    return s


# Names that begin with one of these read as a fragment whenever a noun sits in front of
# them: "wheat yellow mosaic virus" / "zucchini yellow mosaic virus" are different viruses
# from the bare "Yellow mosaic virus" species those papers never mention.
GENERIC_HEAD = {
    "yellow", "mosaic", "latent", "mild", "ringspot", "leaf", "vein", "stripe", "stripey",
    "dwarf", "spot", "mottle", "necrosis", "necrotic", "chlorosis", "chlorotic", "fleck",
    "streak", "stunt", "curl", "clearing", "banding", "patch", "blotch", "bushy", "crinkle",
    "enation", "line", "pattern", "ring", "rugose", "stripe", "tatter", "yellowing",
}
_HW_BEFORE = re.compile(r"([A-Za-z][A-Za-z\-]*)[\s\-]+$")
STOPWORD_BEFORE = {
    "the", "a", "an", "of", "and", "or", "in", "on", "at", "by", "for", "to", "from",
    "with", "as", "this", "that", "these", "those", "its", "their", "his", "her", "our",
    "both", "either", "neither", "each", "any", "all", "some", "no", "not", "than",
    "during", "after", "before", "while", "where", "when", "which", "whose", "that",
}


def _generic_head(term: str) -> bool:
    first = re.split(r"[\s\-]", term.strip().lower())[0] if term.strip() else ""
    return first in GENERIC_HEAD


def _fragment_of_longer_name(sent: str, low: str, term: str) -> bool:
    """True when every occurrence of `term` is preceded by a noun, i.e. it is the tail of
    a different, longer virus name. Only applied to generic-headed names, where a match is
    otherwise far too easy to pick up from "wheat yellow mosaic virus"."""
    if not _generic_head(term):
        return False
    t = term.lower()
    pos = low.find(t)
    while pos >= 0:
        head = low[:pos]
        m = _HW_BEFORE.search(head)
        if not m or m.group(1) in STOPWORD_BEFORE or m.group(1).endswith("virus"):
            return False
        pos = low.find(t, pos + 1)
    return True


def has_name(sent: str, terms: list[tuple[bool, str]]) -> bool:
    low = sent.lower()
    for cs, t in terms:
        if cs:
            if re.search(r"\b" + re.escape(t) + r"\b", sent):
                return True
        elif t.lower() in low:
            # A short generic name ("Yellow mosaic virus") is routinely a suffix of a
            # longer one ("wheat yellow mosaic virus", "zucchini yellow mosaic virus").
            # Only count the hit when it survives removing the longer catalogue names and
            # is not preceded by the noun that makes it a different virus.
            if _fragment_of_longer_name(sent, low, t):
                continue
            if not longer_names(t):
                return True
            if t.lower() in strip_longer(sent, t).lower():
                return True
    return False


def acronyms(name: str) -> list[str]:
    base = re.sub(r"\([^)]*\)", " ", name)
    base = re.sub(r"\bvirus(es)?\b", "", base, flags=re.I)
    words = [w for w in re.findall(r"[A-Za-z]+", base) if len(w) > 1]
    if not words:
        return []
    ini = "".join(w[0] for w in words).upper()
    out = {ini, ini + "V"}
    return sorted(a for a in out if len(a) >= 3)


def paper_on_topic(names: list[str], h: dict, ft: str = "") -> bool:
    """Paper-level gate: is this paper about THIS virus?

    Deliberately does NOT require a vector/transmission word here. Many papers whose
    abstract is about resistance or genomics still carry the vector evidence in the
    results or acknowledgements, so the vector test belongs sentence-by-sentence in
    make_card(), not at paper level. Requiring it here silently discarded them.
    """
    terms = alias_terms(names)
    head = " ".join([h.get("title", ""), h.get("abstract") or ""])
    if has_name(head, terms):
        return True
    # abstract missing or abbreviated away: fall back to the full text opening
    return bool(ft) and has_name(ft[:40000], terms)


CLAUSE_SPLIT = re.compile(
    r";|,?\s+(?:while|whereas|although|though|but|however|where|unlike|in\s+contrast)\s+|"
    r",\s+and\s+(?=[A-Z][a-z]+ (?:\w+ )?virus\b)|\.\s+", re.I)
# Expression-vector phrasing: the noun 'vector' is a genetic construct here, and the
# sentence is about cloning/overexpression regardless of which insects it mentions.
# Kept narrow: 'by its vector-an aphid' is a REAL insect statement, so a bare 'vector'
# must never trigger this guard -- only construct-specific collocations may.
EXPRESSION_VECTOR = re.compile(
    r"(?:as|used\s+as|using|serves?\s+as)\s+(?:a|an|the)?\s*"
    r"(?:expression\s+|viral\s+|binary\s+|cloning\s+)?vector\s+for|"
    r"expression\s+vector|cloning\s+vector|binary\s+vector|shuttle\s+vector|"
    r"vector\s+construct|viral\s+expression\s+vector|"
    r"\bVIGS\b|virus-induced gene silencing|transient\s+(?:over)?expression|"
    r"agroinfiltration|agroinoculat|recombinant\s+vector", re.I)
# Vector words. A vector word + "borne"/"transmitted" is only a claim about the virus
# named next to it ("the eriophyid mite-transmitted Wheat mosaic virus", "the
# aphid-transmitted Pepper veinal mottle virus"); standing alone it is usually part of
# some OTHER virus's name -- "cucurbit aphid-borne yellows virus", "garlic mite-borne
# mosaic virus" -- and reading that as a statement gave Melon necrotic spot virus an
# Aphididae row from a CABYV sentence (its vector is the fungus Olpidium bornovanus),
# and gave Panicum mosaic virus one from a satellite-tobacco-necrosis sentence. That one
# hole produced 105 of 380 family-level rows, so `_attrib_is_claim` now decides.
GUILD_PAT = (r"aphids?|whitefl\w*|thrips?|leafhoppers?|planthoppers?|treehoppers?|triozids?|"
             r"mealybugs?|beetles?|weevils?|coccinellids?|scarab\w*|"
             r"mites?|eriophyids?|flat mites?|tenuipalpids?|tetranychids?|nematodes?|psyllids?|"
             r"Olpidium|Polymyxa|Spongospora|Synchytrium|Physoderma")
ATTRIB = re.compile(r"\b(?:" + GUILD_PAT + r")[\s\-]+(?:borne|transmitted)\b", re.I)
GUILD_BY = re.compile(
    r"\bby\s+(?:the\s+|a\s+|an\s+|its\s+)?"
    r"(?:adults?\s+|apterous\s+|winged\s+|viruliferous\s+|both\s+)?"
    r"(?:" + GUILD_PAT + r")s?\b", re.I)

# "the mikado ... is an eriophyid mite-transmitted virus": the phrase modifies a generic
# head noun and the virus is the subject named just before it. Only these two shapes are
# read as claims, and only when the target sits within three filler words.
INTERVENING_STOP = {"from", "to", "by", "with", "without", "via", "of", "among",
                    "between", "protects", "protect", "infects", "infect",
                    "causes", "cause", "shares", "than", "that", "which", "whose",
                    "and", "or", "but", "nor"}
ATTRIB_HEAD = {"virus", "viruses", "agent", "pathogen", "isolate", "strain",
               "particle", "particles", "disease", "member", "members"}

# "PopMV is a Carlavirus and not a Potyvirus nor a mite-borne virus" is a denial, and
# reading it as a claim would assert the opposite of the paper.
NEGATION = re.compile(
    r"\b(?:not|nor|never|neither|unlikely|no\s+evidence|did\s+not|does\s+not|"
    r"failed\s+to|isn't|aren't|wasn't|weren't|unsupported)\b", re.I)

# Directional transmission relations. 'vector' alone is deliberately absent: it is the
# most ambiguous word in this literature (insect / plasmid / nematode).
TRANSMIT_VERB = r"(?:transmi|inocul|acquir|vectored|mediated|spread|infect)\w*"
TRANSMIT_REL = re.compile(
    r"(?:transmitted|transmits|transmit|transmission|transmissible|"
    r"vectored|mediated|inoculated)\s+(?:by|with|via|through)|"
    r"(?:vector|vectors)\s+of|"
    r"transmitted\s+(?:in|semi|non|persistently|circulatively)|"
    r"by\s+(?:its\s+|a\s+|the\s+)?(?:insect\s+|aphid\s+|nematode\s+)?vector\b|"
    # Long-range form: "mechanically transmitted but also horizontally by beetles".
    # The phrase after "by" must look like a vector, otherwise "acquired from CABYV by
    # recombination" would count as a transmission statement.
    + TRANSMIT_VERB + r"[^.;]{0,60}?\bby\s+(?:[A-Za-z][a-z\-]*\s+){0,3}?(?:"
    + GUILD_PAT + "|" + "|".join(VECTOR_GENERA) + r")(?![\s\-]*(?:borne|transmitted))", re.I)

# Guild of a named vector genus, used to reach the vector Family column when the
# sentence names a genus but not a species.
# Every genus in VECTOR_GENERA must have an entry here: clause_bind() only accepts a
# species-level vector when its genus is in this map (otherwise the record is dropped
# silently).  79 of the 103 curated genera were missing at first, so sentences naming
# Sogatella furcifera, Sitobion avenae or Bactericera cockerelli lost their vector
# entirely.  Keys are the genus, values the guild tier used by GUILD_FAMILY.
GENUS_GUILD = {
    "Xiphinema": "nematode", "Longidorus": "nematode", "Paralongidorus": "nematode",
    "Paratrichodorus": "nematode", "Trichodorus": "nematode", "Nanidorus": "nematode",
    "Xiphinemella": "nematode",
    "Olpidium": "fungus", "Polymyxa": "fungus", "Spongospora": "fungus",
    "Synchytrium": "synchytrium", "Physoderma": "physoderma",
    "Aphis": "aphid", "Myzus": "aphid", "Rhopalosiphum": "aphid",
    "Macrosiphum": "aphid", "Acyrthosiphon": "aphid", "Schizaphis": "aphid",
    "Sitobion": "aphid", "Aulacorthum": "aphid", "Brevicoryne": "aphid",
    "Diuraphis": "aphid", "Cavariella": "aphid", "Phorodon": "aphid",
    "Hyalopterus": "aphid", "Therioaphis": "aphid", "Lipaphis": "aphid",
    "Myzaphis": "aphid", "Chaetosiphon": "aphid", "Amphorophora": "aphid",
    "Nasonovia": "aphid", "Uroleucon": "aphid", "Metopolophium": "aphid",
    "Anuraphis": "aphid",
    "Toxoptera": "aphid", "Brachycaudus": "aphid", "Cryptomyzus": "aphid",
    "Dysaphis": "aphid", "Longicaudus": "aphid", "Megoura": "aphid",
    "Rhopalomyzus": "aphid", "Illinoia": "aphid", "Wahlgreniella": "aphid",
    "Bemisia": "whitefly", "Trialeurodes": "whitefly", "Aleurodicus": "whitefly",
    "Aleurocanthus": "whitefly", "Aleurothrixus": "whitefly",
    "Dialeurodes": "whitefly", "Parabemisia": "whitefly", "Pealius": "whitefly",
    "Siphoninus": "whitefly",
    "Frankliniella": "thrips", "Scirtothrips": "thrips", "Thrips": "thrips",
    "Anaphothrips": "thrips", "Microcephalothrips": "thrips",
    "Echinothrips": "thrips", "Hercinothrips": "thrips", "Caliothrips": "thrips",
    "Nephotettix": "leafhopper", "Empoasca": "leafhopper", "Circulifer": "leafhopper",
    "Macrosteles": "leafhopper", "Psammotettix": "leafhopper", "Recilia": "leafhopper",
    "Graminella": "leafhopper", "Homalodisca": "leafhopper", "Cicadulina": "leafhopper",
    "Orosius": "leafhopper", "Agallia": "leafhopper", "Nesoclutha": "leafhopper",
    "Austroagallia": "leafhopper", "Exitianus": "leafhopper",
    "Balclutha": "leafhopper", "Cofana": "leafhopper",
    "Cicadella": "leafhopper", "Draeculacephala": "leafhopper",
    "Aphrodes": "leafhopper", "Euscelidius": "leafhopper",
    "Zygina": "leafhopper", "Arboridia": "leafhopper",
    "Laodelphax": "planthopper", "Nilaparvata": "planthopper",
    "Sogatella": "planthopper", "Peregrinus": "planthopper",
    "Tagosodes": "planthopper", "Delphacodes": "planthopper",
    "Toyama": "planthopper", "Unkanodes": "planthopper",
    "Terthron": "planthopper", "Metadelphax": "planthopper",
    "Perkinsiella": "planthopper", "Saccharosydne": "planthopper",
    "Micrutalis": "treehopper", "Spissistilus": "treehopper",
    "Umbonia": "treehopper", "Entylia": "treehopper",
    "Bactericera": "psyllid", "Cacopsylla": "psyllid", "Diaphorina": "psyllid",
    "Trioza": "triozid", "Paratrioza": "triozid",
    "Planococcus": "mealybug", "Pseudococcus": "mealybug",
    "Phenacoccus": "mealybug", "Ferrisia": "mealybug", "Maconellicoccus": "mealybug",
    "Paracoccus": "mealybug", "Dysmicoccus": "mealybug",
    "Nipaecoccus": "mealybug", "Rastrococcus": "mealybug",
    "Saccharicoccus": "mealybug",
    "Acalymma": "beetle", "Diabrotica": "beetle", "Cerotoma": "beetle",
    "Oulema": "beetle", "Chaetocnema": "beetle", "Systena": "beetle",
    "Phyllotreta": "beetle",
    "Colaspis": "beetle", "Leptinotarsa": "beetle", "Psylliodes": "beetle",
    "Epitrix": "beetle",
    "Epilachna": "coccinellid", "Henosepilachna": "coccinellid",
    "Popillia": "scarab",
    "Aceria": "mite", "Brevipalpus": "mite", "Vasates": "mite",
    "Phyllocoptes": "mite", "Abacarus": "mite", "Calacarus": "mite",
    "Retracrus": "mite",
    "Eriophyes": "mite", "Colomerus": "mite", "Cecidophyopsis": "mite",
    "Aculops": "mite", "Aculus": "mite", "Epitrimerus": "mite",
    "Calepitrimerus": "mite",
    "Tenuipalpus": "tenuipalpid", "Cenopalpus": "tenuipalpid",
    "Tetranychus": "tetranychid", "Eotetranychus": "tetranychid",
}
# Order-preserving guild tiers: a named species always beats a guild-level mention.
GUILD_FAMILY = {
    "aphid": "Aphididae", "whitefly": "Aleyrodidae", "thrips": "Thripidae",
    "leafhopper": "Cicadellidae", "planthopper": "Delphacidae",
    "treehopper": "Membracidae", "psyllid": "Psyllidae", "triozid": "Triozidae",
    "mealybug": "Pseudococcidae", "beetle": "Chrysomelidae",
    "coccinellid": "Coccinellidae", "scarab": "Scarabaeidae",
    "mite": "Eriophyidae", "tenuipalpid": "Tenuipalpidae",
    "tetranychid": "Tetranychidae",
    "nematode": "Longidoridae", "fungus": "Olpidiaceae",
    "synchytrium": "Synchytriaceae", "physoderma": "Physodermataceae",
}
GUILD_WORD = {
    "aphid": r"aphid", "whitefly": r"whitefl", "thrips": r"thrip",
    "leafhopper": r"leafhopper", "planthopper": r"planthopper",
    "treehopper": r"treehopper", "psyllid": r"psyllid", "triozid": r"triozid",
    "mealybug": r"mealybug", "beetle": r"beetle|weevil|chrysomelid",
    "coccinellid": r"ladybird|ladybug|coccinellid", "scarab": r"scarab",
    # "false spider mite" is a Tenuipalpidae (Brevipalpus), not a spider mite: the
    # three mite guilds must never claim each other's wording, or Citrus leprosis
    # virus C lands under Tetranychidae when the sentence says flat mite.
    "mite": r"eriophyid|(?<!spider )mite",
    "tenuipalpid": r"flat mite|tenuipalpid|false spider",
    "tetranychid": r"(?<!false )spider mite|tetranychid",
    "nematode": r"nematode",
    "fungus": r"Olpidium|Polymyxa|Spongospora",
    "synchytrium": r"Synchytrium", "physoderma": r"Physoderma",
}

# A hedged guess is not a record. Phrases like "we predict that a treehopper could
# be the vector", "implying that Tetranychids could also be vectors of RLBV" or
# "Spissistilus festinus is the likely vector of GRBV" appear in discussion sections
# and would resolve to a clean taxon, yet they are hypotheses rather than transmission
# records. Incomplete is acceptable, wrong is not, so such sentences are skipped.
SPECULATIVE_VECTOR = re.compile(
    r"\b(?:predict\w*|hypothes\w*|speculat\w*)\b[^.;]{0,80}?\bvectors?\b"
    r"|\b(?:could|may|might|can)\s+(?:also\s+)?be\s+(?:a\s+|the\s+)?"
    r"(?:likely\s+|possible\s+|potential\s+|putative\s+)?vectors?\b"
    r"|\b(?:likely|probable|possible|potential|putative|candidate|suspected|presumed)\s+"
    r"(?:[a-z]{3,}\s+)?vectors?\b"
    r"|\bvectors?\s+(?:remains?|is|are)\s+(?:to\s+be\s+)?(?:unclear|unknown|unconfirmed)\b"
    r"|\b(?:needs?|required?|remains?)\b[^.;]{0,30}?\bto\s+be\s+"
    r"(?:confirmed|verified|determined|established)\b",
    re.I)

# "The objectives of this study are to identify potential insect vectors of KoMV"
# states a research plan, not a transmission record. Such sentences can contain both
# "vectors of <virus>" and the word "aphid" ("... and to assess the biotic and abiotic
# factors affecting aphid transmission of KoMV"), so they must be skipped explicitly.
OBJECTIVE_SENT = re.compile(
    r"\b(?:the\s+)?(?:aims?|objectives?|goals?|purposes?)\s+of\s+"
    r"(?:this|the|our|these)\s+(?:study|studies|work|research|paper|review|survey)\b"
    r"|\b(?:we|this study|this work)\s+(?:aim|aimed|aims|set\s+out|sought|attempt|attempted)\b"
    r"|\bin\s+this\s+(?:study|work|paper)\s*,?\s+we\b",
    re.I)

OTHER_VIRUS_NAME = re.compile(r"(?:[A-Z][a-z]+\s+){1,4}(?:virus|viruses)\b")


def _name_span(c: str, m) -> str:
    """The virus name that an attributive guild phrase belongs to.

    "cowpea aphid-borne mosaic virus" -> that whole name; "the eriophyid
    mite-transmitted Wheat mosaic virus" -> the phrase plus "Wheat mosaic virus".
    Words to the left are kept because the guild word can sit inside the name.
    """
    left = c[:m.start()]
    # The name may start before the phrase ("cucurbit aphid-borne yellows virus"), but
    # only inside the same noun phrase: a comma, bracket or coordination means the words
    # to the left belong to a different, earlier name -- which is how "pollen-transmitted
    # raspberry bushy dwarf virus (RBDV) and aphid-transmitted viruses" once counted as an
    # aphid claim about RBDV.
    cut = max(left.rfind(","), left.rfind("("), left.rfind(")"),
              left.rfind(";"), left.rfind(":"), left.rfind(" - "))
    left = left[cut + 1:] if cut >= 0 else left
    left = re.split(r"\b(?:and|or|but|as\s+well\s+as)\b", left)[-1]
    left = " ".join(left.split()[-4:])
    hit = re.match(r"[^.;]{0,60}?\b(?:virus|viruses)\b", c[m.end():], re.I)
    return (left + " " + m.group(0) + " " + (hit.group(0) if hit else "")).strip()


def _attrib_is_claim(c: str, a, terms: list[tuple[bool, str]]) -> bool:
    """Does this attributive phrase make a statement about *this* virus?

    Accepted when the name the phrase modifies is the target's own name
    ("cucurbit aphid-borne yellows virus" for CABYV), or when the target is named
    just before it ("Wheat mosaic virus ... is an eriophyid mite-transmitted virus",
    "Blackcurrant reversion virus, the mite-transmitted agent of ...").
    Rejected otherwise -- that is the CABYV-inside-an-MNSV-sentence case.
    """
    if NEGATION.search(c[max(0, a.start() - 60):a.start()]):
        return False
    if has_name(_name_span(c, a), terms):
        return True
    before = " ".join(c[:a.start()].split()[-8:])
    marked = before
    for cs, t in terms:
        marked = re.sub(re.escape(t), "|", marked) if cs else \
            re.sub(re.escape(t), "|", marked, flags=re.I)
    if "|" not in marked:
        return False
    inter = marked.rsplit("|", 1)[1]        # text between the target and the phrase
    inter = re.sub(r"\([^)]*\)", " ", inter)  # "(WMoV)" is part of the name
    if re.search(r"\bvirus(?:es)?\b", inter, re.I):
        return False
    words = re.findall(r"[A-Za-z][\w\-]*", inter)
    if len(words) > 3 or any(w.lower() in INTERVENING_STOP for w in words):
        return False
    head = re.match(r"[^\w]*([A-Za-z]+)", c[a.end():])
    return bool(head) and head.group(1).lower() in ATTRIB_HEAD


def _paren_owned_by_other(c: str, m, terms: list[tuple[bool, str]]) -> bool:
    """True when the relation sits inside a parenthesis that belongs to ANOTHER virus.

    "the leaf stripe mosaic symptom of RSMV-infected plants is similar to that of rice
    infected with rice stripe virus (RSV, transmitted by the small brown planthopper)"
    states the planthopper's relation to RSV, yet the whole sentence names RSMV, so the
    clause-level test alone hands RSMV a delphacid vector it does not have.
    """
    head = c[max(0, m.start() - 150):m.start()]
    # The long-range branch of TRANSMIT_REL swallows words before the verb, so anchor the
    # parenthesis scan on the verb itself, not on the start of the match.
    vm = re.search(r"(?:transmitted|transmits|transmit|transmission|transmissible|"
                   r"vectored|mediated|inoculated)\s+(?:by|with|via|through)|vector\s+of",
                   m.group(0), re.I)
    if vm and vm.start() > 0:
        start = m.start() + vm.start()
        head = c[max(0, start - 150):start]
    depth = 0
    opened = -1
    for i in range(len(head) - 1, -1, -1):
        if head[i] == ")":
            depth += 1
        elif head[i] == "(":
            if depth == 0:
                opened = i
                break
            depth -= 1
    if opened < 0:
        return False
    owner = head[:opened]
    if not re.search(r"(?:virus|viruses|[A-Z]{2,6}V)\s*$", owner):
        return False
    # Which virus does the parenthesis actually belong to? The one named immediately
    # before the "(", not any virus mentioned earlier in the sentence -- otherwise
    # "the symptom of RSMV-infected plants resembles rice stripe virus (RSV, transmitted
    # by ...)" would still be excused because RSMV appears in the same window.
    names = re.findall(r"((?:[A-Za-z][a-z\-]+\s+){0,4}(?:virus|viruses)|[A-Z]{2,6}V)\s*$",
                       owner)
    if not names:
        return False
    return not has_name(names[-1], terms)


def _last_name_end(c: str, terms: list[tuple[bool, str]], limit: int) -> int:
    """End offset of the last occurrence of this virus's name before `limit`, or -1."""
    end = -1
    for ci, t in terms:
        if not t:
            continue
        flags = 0 if ci else re.I
        for m in re.finditer(re.escape(t), c[:limit], flags):
            if m.end() > end:
                end = m.end()
    return end


# Loose "… virus" tail: catches names such as "cucurbit aphid-borne yellows virus" that
# OTHER_VIRUS_NAME misses because it only looks for capitalised heads.
_ANY_VIRUS_TAIL = re.compile(r"(?:[A-Za-z][a-z\-]*\s+){1,5}virus\b", re.I)
_DETERMINERS = {"a", "an", "the", "this", "that", "these", "those", "such", "its",
                "their", "any", "each", "every", "one"}
# Words that never occur inside a virus name, so a phrase containing one is a plain
# description ("is a soil-borne virus") rather than the name of a different virus.
_NOT_IN_NAME = _DETERMINERS | {
    "is", "are", "was", "were", "be", "been", "being", "has", "have", "had", "can",
    "could", "may", "might", "will", "would", "should", "of", "and", "or", "but", "with",
    "by", "in", "on", "at", "to", "from", "for", "as", "than", "which", "who", "whom",
    "it", "he", "she", "they", "we", "you", "not", "only", "also", "both", "all", "some",
    "no", "more", "most", "very", "well", "such", "same", "other", "another",
}


def _other_virus_between(seg: str) -> bool:
    """True when a *named* virus sits in `seg`, ignoring generic "a soil-borne virus".

    A name is recognised by having at least three content words before "virus"
    ("cucurbit aphid-borne yellows virus"); one or two ("a soil-borne virus",
    "mosaic virus") is a description, not somebody else's name.
    """
    for m in _ANY_VIRUS_TAIL.finditer(seg):
        words = [w.lower() for w in m.group(0).split()[:-1]]      # drop the word "virus"
        # keep only the run of content words after the last function word: in
        # "acquired from cucurbit aphid-borne yellows virus" that is the name itself.
        cut = max([i for i, w in enumerate(words) if w in _NOT_IN_NAME], default=-1)
        name = words[cut + 1:]
        if len(name) < 3:
            continue
        if len(name) > 5:
            name = name[-5:]
        return True
    return False


def _relation_owned_by_other(c: str, start: int, terms: list[tuple[bool, str]]) -> bool:
    """True when another virus name sits between our virus and the relation verb.

    "Melon necrotic spot virus was acquired from cucurbit aphid-borne yellows virus
    (CABYV), which is transmitted by Aphis gossypii" is a sentence about CABYV's aphid:
    the target virus is named only before the other virus. A generic "a soil-borne virus
    that is transmitted by ..." is not another name, so it stays acceptable.
    """
    end = _last_name_end(c, terms, start)
    if end < 0:
        return False
    return _other_virus_between(c[end:start])


def _transmission_clause(c: str, nxt: str, terms: list[tuple[bool, str]]) -> str:
    """Return the text holding this virus's transmission statement, or "" if none.

    Three admissible shapes, in order:
      1. a directional relation in this clause ("transmitted by X", "vector of X");
      2. an attributive guild phrase whose object is this very virus
         ("the aphid-transmitted Pepper veinal mottle virus");
      3. a directional relation in the clause that immediately follows, which is how
         a headline sentence ("Sugarcane mosaic virus is ...") reaches its vector.
    Anything else is a sentence that merely happens to contain a vector word -- most
    often inside another virus's name -- and is not evidence.
    """
    m = TRANSMIT_REL.search(c)
    if m:
        start = m.start()
        vm = re.search(r"(?:transmitted|transmits|transmit|transmission|transmissible|"
                       r"vectored|mediated|inoculated)\s+(?:by|with|via|through)|vector\s+of",
                       m.group(0), re.I)
        if vm and vm.start() > 0:
            start = m.start() + vm.start()
        if NEGATION.search(c[max(0, start - 40):start]):
            return ""
        if _paren_owned_by_other(c, m, terms):
            return ""
        if _relation_owned_by_other(c, start, terms):
            return ""
        return c
    a = ATTRIB.search(c)
    if a:
        if _attrib_is_claim(c, a, terms):
            return c
    if nxt:
        n = TRANSMIT_REL.search(nxt)
        if n and not NEGATION.search(nxt[max(0, n.start() - 40):n.start()]):
            # The next clause must name THIS virus to inherit its vector. Allowing it
            # when merely free of another virus name let "RSMV is transmitted by
            # leafhoppers, where the other cytorhabdoviruses are transmitted by
            # planthoppers, aphids or unknown vectors" attach aphids to RSMV.
            if has_name(nxt, terms):
                return c + " " + nxt
        # the split can also leave the vector alone in the next clause: "primarily
        # mechanically transmitted but also horizontally by beetles and aphids"
        elif GUILD_BY.search(nxt) and re.search(r"transmi|inocul", c, re.I) \
                and not NEGATION.search(nxt):
            return c + " " + nxt
    return ""


def _name_strip(s: str, terms: list[tuple[bool, str]]) -> str:
    """Blank out THIS virus's own names before looking for guild words.

    "Cowpea aphid-borne mosaic virus" and "Melon aphid-borne yellows virus" carry a
    guild word inside the species name, so any sentence that names the virus would
    otherwise vote for Aphididae -- including purely mechanical-inoculation papers.
    Species-level binomial scanning still runs on the original clause, so stripping
    cannot hide a vector name.
    """
    out = s
    for cs, t in sorted(terms, key=lambda x: -len(x[1])):
        if cs:
            out = re.sub(r"\b" + re.escape(t) + r"\b", " ", out)
        else:
            out = re.sub(re.escape(t), " ", out, flags=re.I)
    return out


def clause_bind(sent: str, terms: list[tuple[bool, str]],
                virus_names: list[str]) -> tuple[list[str], list[str]]:
    """Return (species_level_vectors, guild_level_vectors) truly bound to this virus.

    A vector qualifies only when the clause that names the virus also carries a
    directional transmission relation reaching a vector. Virions mentioned in a
    neighbouring clause -- including clauses that clearly belong to another virus --
    are dropped, which is what removes the GLRaV mealybugs from an ArMV record.
    """
    if not sent or EXPRESSION_VECTOR.search(sent):
        return [], []
    clauses = [c for c in CLAUSE_SPLIT.split(sent) if c]
    # Second pass: a comma/and/semicolon join between two independent clauses still
    # smuggles the previous virus's vector in ("carlaviruses ... by hop aphids, and
    # ArMV ... by the nematode"). Split again wherever a new virus-led clause starts.
    VIRUS_HEAD = re.compile(
        r"(?<=[,;])\s+(?:and\s+|also\s+|but\s+|whereas\s+)?(?="
        r"(?:[A-Z][a-zA-Z]*\s+){0,6}(?:virus|viruses|viroid|satellite)\b|"
        r"[A-Z]{2,6}V\b)")
    cut = []
    for c in clauses:
        cut.extend(x for x in VIRUS_HEAD.split(c) if x)
    clauses = cut
    # which clauses actually name the target virus?
    mine = [i for i, c in enumerate(clauses) if has_name(c, terms)]
    if not mine:
        return [], []
    species, guilds = [], []
    for i in mine:
        c = clauses[i]
        nxt = clauses[i + 1] if i + 1 < len(clauses) else ""
        cg = _transmission_clause(c, nxt, terms)
        if not cg:
            continue
        for v in vector_binomials(cg):
            g = v.split()[0]
            if GENUS_GUILD.get(g):
                if v not in species:
                    species.append(v)
        scan = _name_strip(cg, terms)
        for gname, pat in GUILD_WORD.items():
            if re.search(r"\b(?:" + pat + r")s?\b", scan, re.I):
                if gname not in guilds:
                    guilds.append(gname)
    # a species-level record supersedes the guild guess for the same guild
    if species:
        named = {GENUS_GUILD.get(v.split()[0]) for v in species}
        guilds = [g for g in guilds if g not in named]
    return species, guilds


def make_card(names: list[str], h: dict, ft: str, max_sent: int = 10) -> dict | None:
    """Extract only sentences that name THIS virus.

    The hard rule (user requirement: incomplete is acceptable, wrong is not):
    every evidence sentence must contain an alias of the target virus, so a generic
    'seed-borne viruses can be removed with bleach' sentence can never be attached
    to a specific virus.
    """
    terms = alias_terms(names)
    if not terms:
        return None
    abstract = h.get("abstract") or ""
    pool = [(s, True) for s in sents(abstract)] + [(s, False) for s in sents(ft)]
    scored = []
    for idx, (s, in_abs) in enumerate(pool):
        if not has_name(s, terms):
            continue
        if SPECULATIVE_VECTOR.search(s) or OBJECTIVE_SENT.search(s):
            # "We predict that a treehopper could be the vector" and "implying that
            # Tetranychids could also be vectors" are hypotheses, not records. The user
            # rule is that an incomplete table is fine but a wrong row is not, so a
            # hedged guess is dropped even when the taxonomy would resolve cleanly.
            # "The objectives of this study are to identify potential insect vectors of
            # KoMV ... aphid transmission of KoMV" is a research plan, same treatment.
            continue
        vec, guilds = clause_bind(s, terms, names)
        mode = mode_from(s)
        sc = 3
        if vec:
            sc += 5
        elif guilds:
            # guild-level evidence is weaker than a named species but still a real
            # transmission statement ("SCMV is transmitted by aphids"), so it must be
            # able to clear the bar on its own.
            sc += 4
        if mode:
            sc += 4
        if HOST_RE.search(s):
            sc += 1
        if in_abs:
            sc += 1
        if re.search(r"\b(table|figure|fig\.)\s*\d", s):
            sc -= 3
        if re.search(r"were screened|was screened", s, re.I):
            sc -= 1
        # A sentence earns its place only if, besides naming the virus, it carries a
        # vector (species or guild level) or an explicit transmission mode.
        if not (vec or guilds or mode):
            continue
        scored.append((sc, idx, s, vec, guilds, mode))
    if not scored:
        return None
    good = [t for t in scored if t[0] >= 7]
    if not good:
        return None
    # A card that names neither a vector nor a transmission mode contributes nothing:
    # it would become a row with empty Vector and empty Mode. Recording 'host only'
    # is a different data product and must not be mixed into the transmission table.
    if not any(v or g or m for _, _, _, v, g, m in good):
        return None
    good.sort(key=lambda x: (-len(x[3]), -len(x[4]), -int(bool(x[5])), x[1]))
    picked, vecs, modes, gs = [], [], [], []
    seen: set[str] = set()
    for _, idx, s, vec, guilds, mode in good:
        k = re.sub(r"\W+", "", s.lower())[:120]
        if k in seen:
            continue
        seen.add(k)
        picked.append(s)
        for v in vec:
            if v not in vecs:
                vecs.append(v)
        for g in guilds:
            if g not in gs:
                gs.append(g)
        if mode and mode not in modes:
            modes.append(mode)
        if len(picked) >= max_sent:
            break
    return {
        "virus": names[0], "names": names,
        "doi": h.get("doi", ""), "pmid": h.get("pmid", ""),
        "pmcid": h.get("pmcid", ""), "title": h.get("title", ""),
        "journal": h.get("journal", ""), "year": h.get("year", ""),
        "authors": h.get("authors", ""), "fulltext": bool(ft),
        "vector_candidates": vecs, "vector_guilds": gs, "mode_candidates": modes,
        "evidence": picked,
    }


def mine_one(names: list[str], want_ft: bool = True, per_query: int = 25,
             max_papers: int = 8) -> list[dict]:
    if isinstance(names, str):
        names = [names]
    terms = " OR ".join(f'"{n}"' for n in names[:6] if n)
    q = (f'({terms}) AND (transmi* OR vector* OR insect* OR aphid* OR whitefl* '
         f'OR thrip* OR leafhopper* OR planthopper* OR psyllid* OR mite* OR '
         f'nematode* OR beetle*)')
    hits = []
    for sort in ("CITED desc", ""):
        hits += epmc_search(q, page_size=per_query, sort=sort)
    out, seen = [], set()
    for h in hits:
        k = h.get("doi") or h.get("pmid") or h.get("id")
        if not k or k in seen:
            continue
        if PREPRINT_RE.match(h.get("doi", "") or ""):
            continue
        if not paper_on_topic(names, h):
            continue
        seen.add(k)
        ft = epmc_fulltext(h["pmcid"]) if (want_ft and h.get("pmcid")) else ""
        c = make_card(names, h, ft)
        if c:
            out.append(c)
        if len(out) >= max_papers:
            break
    return out


# ── commands ───────────────────────────────────────────────────────────────
def cmd_mine(a) -> None:
    rows = list(csv.DictReader((HERE / a.targets).open(encoding="utf-8"), delimiter="\t"))
    if a.family:
        want = set(a.family.split(","))
        rows = [r for r in rows if r["family"] in want]
    if a.only_gap:
        rows = [r for r in rows if r["in_vipdb"] == "no"]
    rows = rows[a.shard::max(1, a.nshards)]
    CARDS.mkdir(exist_ok=True)
    out = Path(a.out) if a.out else CARDS / f"cards_{a.shard:02d}.jsonl"
    n = 0
    with out.open("w", encoding="utf-8") as fh:
        for i, r in enumerate(rows, 1):
            cards = mine_one(r["search_name"], want_ft=not a.no_fulltext,
                             max_papers=a.max_papers)
            for c in cards:
                c["genus"] = r["genus"]
                c["family"] = r["family"]
                c["ictv_species"] = r["ictv_species"]
                c["taxid"] = r["taxid"]
                c["lineage"] = r["lineage"]
                fh.write(json.dumps(c, ensure_ascii=False) + "\n")
                n += 1
            fh.flush()
            if i % 10 == 0:
                print(f"[{a.shard}] {i}/{len(rows)} {r['search_name']}", file=sys.stderr)
    print(f"shard {a.shard}: {len(rows)} viruses -> {n} cards -> {out}", file=sys.stderr)


def cmd_taxon(a) -> None:
    rec = tax_lookup(name=a.name, taxid=a.taxid)
    if not rec:
        print(json.dumps({"found": False}, ensure_ascii=False))
        return
    print(json.dumps({k: rec.get(k) for k in ("taxid", "name", "rank", "family",
                                             "order", "class", "kingdom", "lineage")}
                     | {"class": classify(rec)}, ensure_ascii=False, indent=1))


def cmd_doi(a) -> None:
    print(json.dumps(doi_check(a.doi), ensure_ascii=False, indent=1))


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    m = sub.add_parser("mine")
    m.add_argument("--targets", default="targets.tsv")
    m.add_argument("--family", default="")
    m.add_argument("--shard", type=int, default=0)
    m.add_argument("--nshards", type=int, default=1)
    m.add_argument("--out", default="")
    m.add_argument("--max-papers", type=int, default=8)
    m.add_argument("--only-gap", action="store_true", default=True)
    m.add_argument("--include-covered", dest="only_gap", action="store_false")
    m.add_argument("--no-fulltext", action="store_true")
    m.set_defaults(func=cmd_mine)

    t = sub.add_parser("taxon")
    t.add_argument("name", nargs="?", default="")
    t.add_argument("--taxid", default="")
    t.set_defaults(func=cmd_taxon)

    d = sub.add_parser("doi")
    d.add_argument("doi")
    d.set_defaults(func=cmd_doi)

    a = ap.parse_args()
    a.func(a)


if __name__ == "__main__":
    main()
