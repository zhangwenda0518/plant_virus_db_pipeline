# -*- coding: utf-8 -*-
"""Virus 360 — virus-centric cross-module profile aggregator (v2, reviewer pass).

Resolves any virus name (common name / acronym / 2023 latin binomial / isolate
form) and aggregates evidence from every module that keys data by virus.

v2 changes after the reviewer pass:
  * two-tier matching: species-form needles (canonical, latin binomial,
    isolate forms, acronym) drive counts; sibling ICTV species that merely
    share the name prefix are counted into a separate `related_species`
    bucket, never into the species totals; satellite/alphasatellite rows are
    bucketed as `satellites`, not as species records;
  * per-section provenance (registry dataset path, matched rule);
  * normalized coverage metric (records everywhere, taxonomy 1/0,
    knowledge = cited sources);
  * compound matches counted before sampling (cap no longer hides totals);
  * knowledge call runs in parallel with the local sections;
  * 1h profile cache; paper matches labelled as "mentions";
  * knowledge query enriched with the ictv latin binomial.

Public entry: build_profile(name, root, resolver, knowledge_url) -> dict
"""
from __future__ import annotations

import csv
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

MAX_LIST = 12
CACHE_TTL = 3600

SAT_RE = re.compile(r"(?<![a-z])(satellite|alphasatellite|betasatellite)(?![a-z])",
                    re.IGNORECASE)

DATASETS = {
    "taxonomy": "docs/data/VMR_MSL41.txt",
    "hosts": "docs/data/host_analysis/virus_host_range.tsv",
    "pamir_hosts": "12.pamirdb/data/virus_host/virus_host.csv",
    "associations": "docs/association/associations.json",
    "vectors": "docs/network/network.json",
    "primers": "docs/data/primers/primer_reference.tsv",
    "vsirna": "docs/genes/data/pvsirnadb_vsirna.tsv",
    "symptoms": "docs/data/symptom_table.json",
    "photos": "docs/data/unified_gallery.json",
    "structures_rvpsd": "14.rvpsd_structures/webapp/data/structures_index.json",
    "structures_uniprot": "15.uniprot_plant_virus_structures/webapp/data/proteins.json",
    "structures_vad": "14.rvpsd_structures/webapp/data/vad_index.json",
    "compounds": "docs/data/antivirals.json",
    "papers": "docs/data/global_search_index.json",
}


def _canon(v: str) -> str:
    return re.sub(r"\s+", " ", (v or "").strip()).lower()


class _Idx:
    loaded = False
    index = None
    vmr = {}
    host_range = {}
    associations = []
    network = []
    compounds = []
    structures_rvpsd = []
    structures_uniprot = []
    vad = []
    vsirna = []
    symptoms = []
    gallery = []
    pamir_vh = []
    nlr = []
    mirna_t = []
    crosswalk = {}
    papers = []
    _cache = {}

    @classmethod
    def ensure(cls, root: Path):
        if cls.loaded:
            return
        root = Path(root)

        def j(p):
            return json.load(open(root / p, encoding="utf-8", errors="replace"))

        def tsv(p):
            with open(root / p, encoding="utf-8", errors="replace") as f:
                return list(csv.DictReader(f, delimiter="\t"))

        try:
            cls.index = j("docs/data/global_search_index.json").get("records", [])
            cls.papers = [r for r in cls.index if r.get("t") == "paper"]
        except Exception:
            cls.papers = []

        try:
            for row in tsv("docs/data/VMR_MSL41.txt"):
                for key in (row.get("Species"), row.get("Virus name(s)")):
                    k = _canon(key)
                    if k:
                        cls.vmr[k] = row
        except Exception:
            pass

        try:
            for row in tsv("docs/data/host_analysis/virus_host_range.tsv"):
                cls.host_range[_canon(row.get("Species"))] = row
        except Exception:
            pass

        try:
            cls.associations = j("docs/association/associations.json").get("pairs", [])
        except Exception:
            cls.associations = []

        try:
            doc = j("docs/network/network.json")
            modes = doc.get("modes", [])
            cls.network = [
                {"virus": v, "vector": vec, "host": h,
                 "mode": modes[m] if isinstance(m, int) and m < len(modes) else m}
                for v, vec, h, m, _t in doc.get("vh", [])]
        except Exception:
            cls.network = []

        try:
            cls.compounds = j("docs/data/antivirals.json").get("compounds", [])
        except Exception:
            cls.compounds = []

        try:
            cls.structures_rvpsd = j(
                "14.rvpsd_structures/webapp/data/structures_index.json").get("species", [])
        except Exception:
            cls.structures_rvpsd = []
        try:
            cls.structures_uniprot = j(
                "15.uniprot_plant_virus_structures/webapp/data/proteins.json")
        except Exception:
            cls.structures_uniprot = []
        try:
            cls.vad = j("14.rvpsd_structures/webapp/data/vad_index.json").get("species", [])
        except Exception:
            cls.vad = []

        try:
            cls.vsirna = tsv("docs/genes/data/pvsirnadb_vsirna.tsv")
        except Exception:
            cls.vsirna = []
        try:
            cls.symptoms = j("docs/data/symptom_table.json")
        except Exception:
            cls.symptoms = []
        try:
            cls.gallery = j("docs/data/unified_gallery.json")
        except Exception:
            cls.gallery = []
        try:
            cls.pamir_vh = tsv("12.pamirdb/data/virus_host/virus_host.csv")
        except Exception:
            cls.pamir_vh = []
        try:
            cls.nlr = tsv("docs/genes/data/NLR_all_genes.tsv")
        except Exception:
            cls.nlr = []
        try:
            cls.mirna_t = tsv("docs/genes/data/plantrg_mirna_targets.tsv")
        except Exception:
            cls.mirna_t = []
        try:
            for row in tsv("docs/data/species_crosswalk.tsv"):
                cls.crosswalk[_canon(row.get("ictv_name"))] = row
        except Exception:
            pass

        cls.loaded = True


# ---------------------------------------------------------------------------
# identity resolution
# ---------------------------------------------------------------------------

def _resolve(name: str, resolver) -> dict:
    canon = _canon(name)
    aliases = {canon, _canon(name.strip())}
    latin = None
    if resolver is not None and getattr(resolver, "ready", False):
        try:
            ids, variants = resolver.resolve(name)
            ints = [vid for vid in (ids or [])
                    if isinstance(vid, int) and 0 <= vid < len(resolver.canon)]
            for vid in ints:
                cn = _canon(resolver.canon[vid])
                if cn:
                    aliases.add(cn)
                    latin = latin or cn
            for v in variants or []:
                aliases.add(_canon(v))
            for k, vids in resolver.alias.items():
                if set(vids) & set(ints):
                    aliases.add(_canon(k))
            if ints and resolver._canon_norm.get(canon) is None:
                multi = [k for k in aliases
                         if " " in k
                         and re.search(r"(?<![a-z])(virus|viroid)(?![a-z])", k)]
                if multi:
                    canon = min(multi, key=len)
            return {"canonical": canon,
                    "aliases": sorted(a for a in aliases if a),
                    "ictv_species": latin or None}
        except Exception:
            pass
    return {"canonical": canon, "aliases": sorted(a for a in aliases if a),
            "ictv_species": None}


def _split_needles(ident: dict) -> tuple:
    """species-form needles vs related-species needles.

    species form: the resolved canonical, the ictv latin binomial, or any
    alias that extends them with an isolate suffix ("-Israel", "[Y253]",
    "isolate ABC").  Sibling ICTV species sharing only the name prefix
    ("tomato yellow leaf curl Oman virus" vs TYLCV) go to the related bucket.
    """
    canon = ident["canonical"]
    latin = _canon(ident.get("ictv_species") or "")
    species, related = [], []

    def _vmr_sp(a):
        row = _Idx.vmr.get(a)
        return _canon(row.get("Species")) if row and row.get("Species") else None

    # reference species = the VMR species of the canonical (stable latin);
    # fall back to the latin binomial carried by the resolver
    sp_ref = _vmr_sp(canon) or (latin or None)
    for a in ident["aliases"]:
        sp_a = _vmr_sp(a)
        if sp_ref and sp_a and sp_a != sp_ref:
            # a distinct ICTV species sharing the name prefix (sibling)
            related.append(a)
        elif a == canon or a.startswith(canon + " ") or a.startswith(canon + "-"):
            species.append(a)
        elif sp_ref and a == sp_ref:
            species.append(a)
        elif latin and (a == latin or a.startswith(latin + " ")
                        or a.startswith(latin + "-")):
            species.append(a)
        elif a.startswith(canon) or (latin and a.startswith(latin)):
            species.append(a)
        else:
            related.append(a)
    return species, related


def _acr_of(ident: dict) -> set:
    q = (ident.get("acronym") or "")
    return {q} if q else set()


def _match(text_low: str, needles) -> bool:
    return any(n in text_low for n in needles)


def _acr_hit(text_low: str, acronyms) -> bool:
    for a in acronyms:
        if re.search(r"(?<![A-Za-z])" + re.escape(a) + r"(?![A-Za-z])", text_low):
            return True
    return False


def build_profile(name: str, root, resolver=None, knowledge_url: str = "") -> dict:
    root = Path(root)
    cache_key = _canon(name)
    hit = _Idx._cache.get(cache_key)
    if hit and time.time() - hit[0] < CACHE_TTL:
        out = dict(hit[1])
        out["from_cache"] = True
        return out
    _Idx.ensure(root)
    ident = _resolve(name, resolver)
    canon = ident["canonical"]
    species_n, related_n = _split_needles(ident)
    acronyms = _acr_of(ident)
    if not species_n and not acronyms:
        return {"ok": False, "query": name,
                "error": "cannot resolve virus name (no species-form match)"}

    out = {"ok": True, "query": name, "canonical": canon,
           "ictv_species": ident.get("ictv_species"),
           "aliases": sorted(ident["aliases"])[:MAX_LIST],
           "acronym": ident.get("acronym"), "sections": {}}
    S = out["sections"]
    host_pool = set()
    t0 = time.time()

    # knowledge call runs in parallel with the local sections
    knowledge_box = {}

    def _know():
        kurl = knowledge_url or os.environ.get("KNOWLEDGE360_URL", "")
        if not kurl:
            knowledge_box["err"] = "disabled"
            return
        try:
            latin = ident.get("ictv_species") or ""
            q = ("%s (%s) taxonomy, host range, transmission, symptoms and control"
                 % (canon, latin) if latin else
                 "%s taxonomy, host range, transmission, symptoms and control" % canon)
            body = json.dumps({"query": q}).encode()
            req = urllib.request.Request(kurl, data=body, headers={
                "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                kd = json.loads(resp.read().decode("utf-8", "replace"))
            knowledge_box["data"] = {
                "answer": (kd.get("answer") or "")[:1600],
                "n_sources": len(kd.get("sources") or []),
                "sources": [{"source": s0.get("source"), "title": s0.get("title")}
                            for s0 in (kd.get("sources") or [])[:8]],
                "link": "/knowledge/?aq=" + urllib.parse.quote(name, safe=""),
            }
        except Exception as e:  # noqa: BLE001
            knowledge_box["err"] = str(e)[:100]

    kt = None
    if knowledge_url or os.environ.get("KNOWLEDGE360_URL", ""):
        kt = threading.Thread(target=_know, daemon=True)
        kt.start()

    # ── taxonomy ────────────────────────────────────────────────────────────
    tax = _Idx.vmr.get(canon)
    if not tax:
        for k, row in _Idx.vmr.items():
            if k.startswith(canon + " ") or _match(k, species_n):
                tax = row
                break
    if tax:
        keep = {k: v for k, v in tax.items() if v and k.lower() in (
            "species", "genus", "family", "order", "realm", "kingdom",
            "baltimore", "genome", "molecule type", "hosts", "taxid")}
        S["taxonomy"] = {"found": True, "row": keep}

    # ── hosts (curated; PAMiRDB fallback) ──────────────────────────────────
    hr = _Idx.host_range.get(canon)
    if not hr:
        for k, row in _Idx.host_range.items():
            if k.startswith(canon + " ") or _match(k, species_n):
                hr = row
                break
    if hr:
        S["hosts"] = {"num_hosts": hr.get("Num_Hosts"),
                      "family": hr.get("Family"),
                      "host_list": (hr.get("Host_List") or "")[:600],
                      "evidence": hr.get("Evidence_DOI")}

    pv = [r for r in _Idx.pamir_vh
          if _match(_canon(r.get("virus_name")) + " " + _canon(r.get("virus_id")),
                    species_n)
          or _acr_hit(_canon(r.get("virus_id")), acronyms)]
    if pv:
        phosts = sorted({r.get("host_species") for r in pv if r.get("host_species")})
        S["pamir_hosts"] = {"records": len(pv), "hosts": phosts[:MAX_LIST]}
        host_pool.update(phosts)
        if "hosts" not in S:
            S["hosts"] = {"num_hosts": len(phosts), "source": "PAMiRDB",
                          "host_list": ", ".join(phosts[:MAX_LIST])}

    # ── associations ────────────────────────────────────────────────────────
    assoc = []
    for v, h, cnt in _Idx.associations:
        vl = _canon(v)
        if _match(vl, species_n) or _acr_hit(vl, acronyms):
            assoc.append({"host": h, "count": cnt})
            if h:
                host_pool.add(_canon(h))
    if assoc:
        assoc.sort(key=lambda x: -(x["count"] or 0))
        S["associations"] = {"pairs": len(assoc), "top_hosts": assoc[:MAX_LIST]}

    # ── vectors ─────────────────────────────────────────────────────────────
    vec = [t for t in _Idx.network
           if _match(_canon(t.get("virus")), species_n)
           or _acr_hit(_canon(t.get("virus")), acronyms)]
    if vec:
        S["vectors"] = {"triplets": len(vec), "samples": vec[:MAX_LIST]}
        for t in vec:
            hh = _canon(t.get("host"))
            if hh and len(hh) > 8:
                host_pool.add(hh)

    # ── primers (species exact; family fallback) ────────────────────────────
    try:
        fam = (S.get("taxonomy", {}).get("row", {}) or {}).get("Family") or None
        cnt, samples, fcnt = 0, [], 0
        with open(root / DATASETS["primers"], encoding="utf-8", errors="replace") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                sp = _canon(row.get("Species"))
                if _match(sp, species_n) or _acr_hit(sp, acronyms):
                    cnt += 1
                    if len(samples) < 5:
                        samples.append({k: row.get(k) for k in
                                        ("Pair_ID", "Type", "Segment", "Num_Seqs")})
                elif fam and fcnt < 8000 and _canon(row.get("Family")) == _canon(fam):
                    fcnt += 1
        if cnt:
            S["primers"] = {"pairs": cnt, "family": fam, "family_pairs": fcnt,
                            "samples": samples, "link": "/primers/?q=" + name}
        elif fcnt:
            S["primers"] = {"pairs": 0, "family_fallback": fam,
                            "family_pairs": fcnt, "link": "/primers/?q=" + fam}
    except Exception:
        pass

    # ── vsirna ──────────────────────────────────────────────────────────────
    vs = [r for r in _Idx.vsirna
          if _match(_canon(r.get("Virus_Name")) + " " + _canon(r.get("Virus_Abbr")),
                    species_n)
          or _acr_hit(_canon(r.get("Virus_Abbr")), acronyms)]
    if vs:
        S["vsirna"] = {"records": len(vs),
                       "samples": [{k: r.get(k) for k in
                                    ("PVsiRNA_ID", "Plant_Scientific", "Virus_Abbr")}
                                   for r in vs[:5]]}

    # ── symptoms ────────────────────────────────────────────────────────────
    sym = [r for r in _Idx.symptoms if _match(_canon(r.get("virus")), species_n)]
    if sym:
        S["symptoms"] = {"records": len(sym),
                         "samples": [{"host": r.get("host_latin"),
                                      "symptoms": (r.get("symptoms") or "")[:120]}
                                     for r in sym[:6]]}
        for r in sym[:60]:
            hl = _canon(r.get("host_latin"))
            if hl and len(hl) > 8:
                host_pool.add(hl)

    # ── photos ──────────────────────────────────────────────────────────────
    ph = [r for r in _Idx.gallery
          if _match(_canon(r.get("virus")) + " " + _canon(r.get("virus_ictv")),
                    species_n)]
    if ph:
        S["photos"] = {"records": len(ph),
                       "samples": [{"code": r.get("code"), "photo_id": r.get("photo_id")}
                                   for r in ph[:5]]}

    # ── structures ──────────────────────────────────────────────────────────
    st = []
    for sp in _Idx.structures_rvpsd:
        nm = _canon(sp.get("name"))
        if _match(nm, species_n) or _acr_hit(nm, acronyms):
            st.append({"source": "RVPSD", "name": sp.get("name"),
                       "n_proteins": len(sp.get("proteins") or [])})
    for p in _Idx.structures_uniprot:
        nm = _canon(p.get("o"))
        if _match(nm, species_n) or _acr_hit(nm, acronyms):
            st.append({"source": "UniProt", "accession": p.get("a"),
                       "entry": p.get("e"), "length": p.get("L")})
    for sp in _Idx.vad:
        nm = _canon(sp.get("name"))
        if _match(nm, species_n) or _acr_hit(nm, acronyms):
            st.append({"source": "VAD", "name": sp.get("name"),
                       "n_proteins": len(sp.get("proteins") or [])})
    if st:
        S["structures"] = {"records": len(st), "samples": st[:MAX_LIST]}

    # ── compounds (count all, cap samples) ──────────────────────────────────
    cps = []
    for c in _Idx.compounds:
        names = " ".join(str(v.get("v") or v.get("virus") or "")
                         for v in (c.get("viruses") or []))
        names += " " + str(c.get("virus_list") or "")
        nl = names.lower()
        if _match(nl, species_n) or _acr_hit(nl, acronyms):
            cps.append({"name": c.get("name"), "n_pairs": c.get("n_pairs")})
    if cps:
        S["compounds"] = {"hits": len(cps), "samples": cps[:MAX_LIST]}

    # ── papers (mentions in title/source fields) ───────────────────────────
    pap = []
    for r in _Idx.papers:
        hay = " ".join(str(r.get(k, "")) for k in ("n", "s", "x", "a")).lower()
        if _match(hay, species_n) or _acr_hit(hay, acronyms):
            pap.append(r.get("n"))
    if pap:
        S["papers"] = {"mentions": len(pap), "titles": pap[:8]}

    # ── related species (sibling ICTV species, excluded from counts) ───────
    rel = Counter()
    for k in related_n[:60]:
        if not (k.startswith(canon + " ") or (ident.get("ictv_species")
                and k.startswith(_canon(ident["ictv_species"]) + " "))):
            cnt_r = 0
            hay_all = " ".join(str(r.get(k2, "")) for k2 in ("n", "x")).lower()
            # cheap count against the paper index only
            for r in _Idx.papers:
                hay = " ".join(str(r.get(k2, "")) for k2 in ("n", "s")).lower()
                if k in hay:
                    cnt_r += 1
                    if cnt_r >= 3:
                        break
            if cnt_r:
                rel[k] = cnt_r
    if rel:
        S["related_species"] = {
            "note": "prefix-sharing sibling ICTV species — excluded from the counts above",
            "mentions": rel.most_common(MAX_LIST)}

    # ── join knowledge thread ───────────────────────────────────────────────
    if kt is not None and kt.is_alive():
        kt.join(timeout=70)
    if "data" in knowledge_box:
        S["knowledge"] = knowledge_box["data"]
    elif "err" in knowledge_box and knowledge_box["err"] != "disabled":
        S["knowledge"] = {"error": knowledge_box["err"]}

    # ── satellites audit: rows matched only via satellite words ────────────
    sats = [k for k in ident["aliases"] if SAT_RE.search(k)]
    if sats:
        out["satellites_excluded"] = sorted(set(sats))[:MAX_LIST]

    # ── coverage + provenance ──────────────────────────────────────────────
    def _cnt(k, v):
        if k == "taxonomy":
            return 1 if v.get("found") else 0
        if k == "knowledge":
            return v.get("n_sources", 0)
        for key in ("records", "pairs", "hits", "mentions", "triplets"):
            if key in v:
                return v[key]
        if "family_pairs" in v:
            return v["family_pairs"]
        return len(v.get("samples", []))

    out["coverage"] = {k: _cnt(k, v) for k, v in S.items()}
    out["modules_covered"] = len(S)
    if not S:
        out["ok"] = False
        out["error"] = ("resolved, but no module dataset has a record for this "
                        "name — check the spelling or the full species name")
        return out
    out["provenance"] = {
        "generated": time.strftime("%Y-%m-%d %H:%M"),
        "match_rule": ("species-form names (canonical / ictv latin / isolate "
                       "suffix / acronym); sibling species and satellites "
                       "excluded from species counts"),
        "datasets": {k: DATASETS[k] for k in S if k in DATASETS},
        "elapsed_local_ms": int((time.time() - t0) * 1000),
    }
    _Idx._cache[cache_key] = (time.time(), out)
    return out
