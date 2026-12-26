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
from collections import Counter, OrderedDict
from pathlib import Path

MAX_LIST = 12
CACHE_TTL = 3600
CACHE_MAX_ENTRIES = 512
ACR_RE_MAX = 512

SAT_RE = re.compile(r"(?<![a-z])(satellite|alphasatellite|betasatellite)(?![a-z])",
                    re.IGNORECASE)

DATASETS = {
    "taxonomy": "data/site/VMR_MSL41.txt",
    "hosts": "data/site/host_analysis/virus_host_range.tsv",
    "pamir_hosts": "src/tools/pamirdb/data/virus_host/virus_host.csv",
    "associations": "src/web/site/association/associations.json",
    "vectors": "src/web/site/network/network.json",
    "primers": "data/site/primers/primer_reference.tsv",
    "vsirna": "src/web/site/genes/data/pvsirnadb_vsirna.tsv",
    "symptoms": "data/site/symptom_table.json",
    "photos": "data/site/unified_gallery.json",
    "structures_rvpsd": "src/tools/rvpsd_structures/webapp/data/structures_index.json",
    "structures_uniprot": "src/tools/uniprot_structures/webapp/data/proteins.json",
    "structures_vad": "src/tools/rvpsd_structures/webapp/data/vad_index.json",
    "compounds": "data/site/antivirals.json",
    "papers": "data/site/global_search_corpus.json",
}


def _canon(v: str) -> str:
    # 2026-12-07 perf: called ~1.3M times while loading the indexes. The regex
    # only matters when there are whitespace runs; skip it for the common case.
    s = (v or "").strip()
    if "  " in s or "\t" in s or "\n" in s:
        s = re.sub(r"\s+", " ", s)
    return s.lower()


class _Idx:
    loaded = False
    index = None
    vmr = {}
    host_range = {}
    host_tax = {}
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
    _cache = OrderedDict()
    _cache_lock = threading.Lock()
    # 2026-12-07: worker startup warms this in a background thread; requests that
    # arrive meanwhile wait here instead of racing a second full load.
    _load_lock = threading.Lock()
    preferred_common = {}
    common_to_ictv = {}
    acronyms_by_key = {}
    registry = {}

    @classmethod
    def ensure(cls, root: Path):
        if cls.loaded:
            return
        with cls._load_lock:
            if cls.loaded:
                return
            cls._load(root)

    @classmethod
    def _load(cls, root: Path):
        root = Path(root)

        def j(p):
            return json.load(open(root / p, encoding="utf-8", errors="replace"))

        def tsv(p):
            with open(root / p, encoding="utf-8", errors="replace") as f:
                return list(csv.DictReader(f, delimiter="\t"))

        # 2026-12: 检索索引拆为核心 + 文献/基因分片，病毒记录在核心、
        # 文献在分片；两片合并后再建 papers 索引。
        try:
            cls.index = j("data/site/global_search_index.json").get("records", [])
        except Exception:
            cls.index = []
        try:
            cls.index += j("data/site/global_search_corpus.json").get("records", [])
        except Exception:
            pass
        try:
            cls.papers = [r for r in cls.index if r.get("t") == "paper"]
        except Exception:
            cls.papers = []

        try:
            for row in tsv("data/site/VMR_MSL41.txt"):
                for key in (row.get("Species"), row.get("Virus name(s)")):
                    k = _canon(key)
                    if k:
                        cls.vmr[k] = row
        except Exception:
            pass

        try:
            for row in tsv("data/site/host_analysis/virus_host_range.tsv"):
                cls.host_range[_canon(row.get("Species"))] = row
        except Exception:
            pass

        try:
            for row in tsv("data/site/host_analysis/host_taxonomy.tsv"):
                name = (row.get("Host") or "").strip()
                if name:
                    cls.host_tax[name] = row
        except Exception:
            cls.host_tax = {}

        try:
            cls.associations = j("src/web/site/association/associations.json").get("pairs", [])
        except Exception:
            cls.associations = []

        try:
            doc = j("src/web/site/network/network.json")
            modes = doc.get("modes", [])
            cls.network = [
                {"virus": v, "vector": vec, "host": h,
                 "mode": modes[m] if isinstance(m, int) and m < len(modes) else m}
                for v, vec, h, m, _t in doc.get("vh", [])]
        except Exception:
            cls.network = []

        try:
            cls.compounds = j("data/site/antivirals.json").get("compounds", [])
        except Exception:
            cls.compounds = []

        try:
            cls.structures_rvpsd = j(
                "src/tools/rvpsd_structures/webapp/data/structures_index.json").get("species", [])
        except Exception:
            cls.structures_rvpsd = []
        try:
            cls.structures_uniprot = j(
                "src/tools/uniprot_structures/webapp/data/proteins.json")
        except Exception:
            cls.structures_uniprot = []
        try:
            cls.vad = j("src/tools/rvpsd_structures/webapp/data/vad_index.json").get("species", [])
        except Exception:
            cls.vad = []

        try:
            cls.vsirna = tsv("src/web/site/genes/data/pvsirnadb_vsirna.tsv")
        except Exception:
            cls.vsirna = []
        try:
            cls.symptoms = j("data/site/symptom_table.json")
        except Exception:
            cls.symptoms = []
        try:
            cls.gallery = j("data/site/unified_gallery.json")
        except Exception:
            cls.gallery = []
        try:
            cls.pamir_vh = tsv("src/tools/pamirdb/data/virus_host/virus_host.csv")
        except Exception:
            cls.pamir_vh = []
        try:
            cls.nlr = tsv("src/web/site/genes/data/NLR_all_genes.tsv")
        except Exception:
            cls.nlr = []
        try:
            cls.mirna_t = tsv("src/web/site/genes/data/plantrg_mirna_targets.tsv")
        except Exception:
            cls.mirna_t = []
        try:
            for row in tsv("data/site/species_crosswalk.tsv"):
                cls.crosswalk[_canon(row.get("ictv_name"))] = row
        except Exception:
            pass

        # 2026-12-07 perf: precompute the canonical/lowercase haystacks once.
        # build_profile used to call _canon (regex sub) ~1,000,000 times per
        # request across vsirna/papers/gallery/compounds — ~1 s of pure CPU.
        try:
            cls.vsirna_hay = [(_canon(r.get("Virus_Name")) + " " +
                               _canon(r.get("Virus_Abbr")),
                               _canon(r.get("Virus_Abbr")), r)
                              for r in cls.vsirna]
            cls.symptoms_hay = [(_canon(r.get("virus")), r) for r in cls.symptoms]
            cls.gallery_hay = [(_canon(r.get("virus")) + " " +
                                _canon(r.get("virus_ictv")), r)
                               for r in cls.gallery]
            cls.compounds_hay = []
            for c in cls.compounds:
                names = " ".join(str(v.get("v") or v.get("virus") or "")
                                 for v in (c.get("viruses") or []))
                names += " " + str(c.get("virus_list") or "")
                cls.compounds_hay.append((names.lower(), c))
            cls.papers_hay = []
            cls.papers_ns_hay = []
            for r in cls.papers:
                cls.papers_hay.append((
                    " ".join(str(r.get(k, "")) for k in ("n", "s", "x", "a")).lower(),
                    r.get("n")))
                cls.papers_ns_hay.append(
                    " ".join(str(r.get(k, "")) for k in ("n", "s")).lower())
        except Exception:
            cls.vsirna_hay = []
            cls.symptoms_hay = []
            cls.gallery_hay = []
            cls.compounds_hay = []
            cls.papers_hay = []
            cls.papers_ns_hay = []

        # 2026-12-07 perf: the 19 MB primer_reference.tsv used to be re-read and
        # parsed on every profile build (~3.9 s per cold virus name). Aggregate
        # it once here; the profile then scans ~4.8k species keys, not 100k rows.
        try:
            by_sp, by_fam = {}, {}
            with open(root / DATASETS["primers"], encoding="utf-8",
                      errors="replace") as f:
                for row in csv.DictReader(f, delimiter="\t"):
                    sp = _canon(row.get("Species"))
                    fam = _canon(row.get("Family"))
                    sample = {k: row.get(k) for k in
                              ("Pair_ID", "Type", "Segment", "Num_Seqs")}
                    slot = by_sp.get(sp)
                    if slot is None:
                        slot = by_sp[sp] = {"n": 0, "samples": []}
                    slot["n"] += 1
                    if len(slot["samples"]) < 5:
                        slot["samples"].append(sample)
                    if fam:
                        by_fam.setdefault(fam, []).append((sp, sample))
            cls.primers_by_species = by_sp
            cls.primers_by_family = by_fam
        except Exception:
            cls.primers_by_species = {}
            cls.primers_by_family = {}

        # Primary common names from name_mapping.tsv (Lookup_Key == ICTV_Name
        # rows win over alias rows such as "Kromnek Virus" for TSWV).
        primary, fallback = {}, {}
        acronyms_by_key = {}
        common_to_ictv = {}
        for rel in ("data/site/name_mapping.tsv", "docs/data/name_mapping.tsv",
                    "data/name_mapping.tsv"):
            np = Path(root) / rel
            if not np.is_file():
                continue
            try:
                with np.open(encoding="utf-8-sig", newline="") as fh:
                    for row in csv.DictReader(fh, delimiter="\t"):
                        ictv = _canon(row.get("ICTV_Name"))
                        common = (row.get("Common_Name") or "").strip()
                        if not ictv or not common:
                            continue
                        key = _canon(row.get("Lookup_Key"))
                        abbr = (row.get("Abbreviation") or "").strip().lower()
                        if abbr:
                            for name in (ictv, key, _canon(common)):
                                if name:
                                    acronyms_by_key.setdefault(name, set()).add(abbr)
                        if key == ictv:
                            primary[ictv] = common
                        else:
                            fallback.setdefault(ictv, common)
                break
            except Exception:
                continue
        fallback.update(primary)
        cls.preferred_common = fallback
        for ictv, common in fallback.items():
            if ictv and common:
                common_to_ictv.setdefault(_canon(common), ictv)

        # Stable cross-module identity (PVDB-V...), keyed by canonical ICTV name.
        registry = {}
        for rel in ("data/site/virus_registry.tsv", "docs/data/virus_registry.tsv"):
            rp = Path(root) / rel
            if not rp.is_file():
                continue
            try:
                with rp.open(encoding="utf-8-sig", newline="") as fh:
                    for row in csv.DictReader(fh, delimiter="\t"):
                        k = _canon(row.get("canonical_name"))
                        if k:
                            registry[k] = row
                        for field in ("canonical_name", "common_name", "chinese_name"):
                            nv = _canon(row.get(field))
                            if nv and k:
                                common_to_ictv.setdefault(nv, k)
                        abbr = (row.get("abbreviation") or "").strip().lower()
                        if abbr:
                            for field in ("canonical_name", "common_name",
                                          "chinese_name", "abbreviation"):
                                nv = _canon(row.get(field))
                                if nv:
                                    acronyms_by_key.setdefault(nv, set()).add(abbr)
                        for alias in str(row.get("aliases") or "").split(";"):
                            av = _canon(alias)
                            if av and k:
                                common_to_ictv.setdefault(av, k)
                break
            except Exception:
                continue
        cls.registry = registry
        cls.common_to_ictv = common_to_ictv
        cls.acronyms_by_key = acronyms_by_key
        cls.loaded = True


# ---------------------------------------------------------------------------
# identity resolution
# ---------------------------------------------------------------------------

def _resolve(name: str, resolver) -> dict:
    raw = str(name or "").strip()
    canon = _canon(name)
    aliases = {canon, _canon(raw)}
    latin = None
    acronym = None
    # Keep abbreviation-like inputs (TYLCV, ToBRFV, CMV) as an acronym needle
    # instead of letting generic alias expansion drop it or call it a sibling.
    if (re.fullmatch(r"[A-Za-z0-9-]{2,15}", raw)
            and sum(1 for ch in raw if ch.isupper()) >= 2):
        acronym = raw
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
            idset = set(ints)
            if idset:
                for k, vids in resolver.alias.items():
                    if idset & set(vids or ()):
                        aliases.add(_canon(k))
        except Exception:
            pass
    aliases.discard("")
    # Cross-name bridge (ICTV binomial <-> common name <-> acronym) so that
    # "Tobamovirus fructirugosum", "ToBRFV" and "Tomato brown rugose fruit
    # virus" all resolve to the same identity and the same section counts.
    ictv = None
    for a in sorted(aliases):
        if a in _Idx.common_to_ictv:
            ictv = _Idx.common_to_ictv[a]
            break
    if not ictv:
        for a in sorted(aliases):
            row = _Idx.vmr.get(a)
            sp = _canon(row.get("Species")) if row and row.get("Species") else ""
            if sp:
                ictv = sp
                break
    acronyms = set()
    if acronym:
        acronyms.add(acronym.lower())
    for a in list(aliases) + ([ictv] if ictv else []):
        for ab in _Idx.acronyms_by_key.get(a, ()):
            if ab:
                acronyms.add(ab)
    pref = _Idx.preferred_common.get(ictv) if ictv else ""
    if not pref and ictv:
        reg = _Idx.registry.get(ictv) or {}
        pref = (reg.get("common_name") or "").strip()
    pref_key = _canon(pref)
    if pref_key and (pref_key in aliases or (ictv and canon == ictv)):
        canon = pref_key
    elif not (" " in canon and canon in aliases):
        # Acronym / ICTV / latin / alias query: prefer a species-form name
        # that the resolver already links to this id.
        multi = [k for k in aliases
                 if " " in k
                 and re.search(r"(?<![a-z])(virus|viroid)(?![a-z])", k)]
        if multi:
            canon = min(multi, key=len)
    return {"canonical": canon,
            "aliases": sorted(a for a in aliases if a),
            "ictv_species": ictv or latin or None,
            "acronym": acronym,
            "acronyms": sorted(acronyms)}


def _split_needles(ident: dict) -> tuple:
    """species-form needles vs related-species needles.

    species form: the resolved canonical, the ictv latin binomial, or any
    alias that extends them with an isolate suffix ("-Israel", "[Y253]",
    "isolate ABC").  Sibling ICTV species sharing only the name prefix
    ("tomato yellow leaf curl Oman virus" vs TYLCV) go to the related bucket.
    """
    canon = ident["canonical"]
    latin = _canon(ident.get("ictv_species") or "")
    acr = _canon(ident.get("acronym") or "")
    canon_stem = canon[:-6].strip() if canon.endswith(" virus") else canon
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
        elif re.search(r"[\u4e00-\u9fff]", a):
            # Chinese common name is a species-form alias, not a sibling.
            species.append(a)
        elif canon_stem and re.match(
                r"^" + re.escape(canon_stem) + r"\s+\S.*\svirus$", a):
            # Name with an inserted modifier, e.g. "tomato yellow leaf curl
            # Oman virus": a plausible sibling species, keep in the auditor
            # bucket without polluting species needles.
            related.append(a)
        elif re.search(r"(?<![a-z])(virus|viroid)(?![a-z])", a) and len(a) >= 6:
            # Common name / isolate form of the same species (sp_ref absent or
            # equal above); datasets may label rows with the common name while
            # the query used the ICTV binomial or an acronym.
            species.append(a)
        # else: bare isolate token (e.g. "cuba", "almeria") or abbreviation
        # fragment; keep it as an alias but do not invent a sibling species.
    return species, related


def _acr_of(ident: dict) -> set:
    out = set()
    q = (ident.get("acronym") or "")
    if q:
        out.add(q)
    for a in ident.get("acronyms") or []:
        if a:
            out.add(a)
    return out


def _match(text_low: str, needles) -> bool:
    return any(n in text_low for n in needles)


_ACR_RE = OrderedDict()
_ACR_RE_LOCK = threading.Lock()


def _acr_hit(text_low: str, acronyms) -> bool:
    for a in acronyms:
        a = str(a or "").lower()
        if not a:
            continue
        with _ACR_RE_LOCK:
            rx = _ACR_RE.get(a)
            if rx is not None:
                _ACR_RE.move_to_end(a)
        if rx is None:
            rx = re.compile(
                r"(?<![A-Za-z/])" + re.escape(a) + r"(?![A-Za-z/])",
                re.IGNORECASE)
            with _ACR_RE_LOCK:
                _ACR_RE[a] = rx
                _ACR_RE.move_to_end(a)
                while len(_ACR_RE) > ACR_RE_MAX:
                    _ACR_RE.popitem(last=False)
        if rx.search(text_low or ""):
            return True
    return False


def _cache_get(key):
    now = time.time()
    with _Idx._cache_lock:
        hit = _Idx._cache.get(key)
        if hit is None:
            return None
        if now - hit[0] >= CACHE_TTL:
            _Idx._cache.pop(key, None)
            return None
        _Idx._cache.move_to_end(key)
        return dict(hit[1])


def _cache_put(key, value):
    with _Idx._cache_lock:
        _Idx._cache[key] = (time.time(), value)
        _Idx._cache.move_to_end(key)
        while len(_Idx._cache) > CACHE_MAX_ENTRIES:
            _Idx._cache.popitem(last=False)


def build_profile(name: str, root, resolver=None, knowledge_url: str = "") -> dict:
    root = Path(root)
    k_url = knowledge_url or os.environ.get("KNOWLEDGE360_URL", "")
    resolver_key = getattr(resolver, "__name__", None) or type(resolver).__name__ if resolver else ""
    cache_key = (_canon(name), str(root), resolver_key, k_url)
    cached = _cache_get(cache_key)
    if cached is not None:
        cached["from_cache"] = True
        return cached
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
    reg = (_Idx.registry.get(_canon(ident.get("ictv_species") or ""))
           or _Idx.registry.get(_canon(canon)))
    if reg and reg.get("virus_id"):
        out["virus_id"] = reg["virus_id"]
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
    if not hr and ident.get("ictv_species"):
        hr = _Idx.host_range.get(_canon(ident["ictv_species"]))
    if not hr:
        # Exact species-form key before substring matches, so segment rows such
        # as "Cucumber mosaic virus RNA1" cannot shadow "Cucumovirus CMV".
        for k in species_n:
            row = _Idx.host_range.get(k)
            if row:
                hr = row
                break
    if not hr:
        for k, row in _Idx.host_range.items():
            if k.startswith(canon + " ") or _match(k, species_n):
                hr = row
                break
    if hr:
        host_names = [h.strip() for h in (hr.get("Host_List") or "").split(";") if h.strip()]
        taxids, species_taxids, unresolved, higher = set(), set(), [], []
        for h in host_names:
            t = _Idx.host_tax.get(h)
            tid = str((t or {}).get("Matched_TaxID") or (t or {}).get("TaxID") or "").strip()
            if t and tid.isdigit():
                taxids.add(tid)
                if str(t.get("Genus") or "").strip():
                    species_taxids.add(tid)
                else:
                    higher.append(h)
            else:
                unresolved.append(h)
        try:
            num_hosts = int(hr.get("Num_Hosts") or len(host_names))
        except (TypeError, ValueError):
            num_hosts = len(host_names)
        try:
            lit_edges = int(hr.get("Lit_Edge_Count") or 0)
        except (TypeError, ValueError):
            lit_edges = None
        S["hosts"] = {
            "num_hosts": num_hosts,
            "host_list_entry_count": len(host_names),
            "family": hr.get("Family"),
            "origin": hr.get("Origin"),
            "lit_edge_count": lit_edges,
            "host_list": "; ".join(host_names),
            "host_list_truncated": False,
            "evidence": hr.get("Evidence_DOI"),
            "quality": {
                "taxonomy_resolved_taxids": len(taxids),
                "taxonomy_resolved_species_taxids": len(species_taxids),
                "higher_level_labels": higher,
                "unresolved_labels": unresolved,
                "note": ("Num_Hosts counts semicolon-separated Host_List entries, "
                         "not deduplicated species; entries may include genus-/family-level "
                         "labels, synonyms, typos or 'unidentified plant'."),
            },
        }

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
    # Uses the aggregates built once in _Idx.ensure; the old version streamed
    # the 19 MB TSV on every request (~3.9 s per uncached virus name).
    try:
        fam = (S.get("taxonomy", {}).get("row", {}) or {}).get("Family") or None
        cnt, samples, fcnt = 0, [], 0
        matched_sp = set()
        for sp, slot in _Idx.primers_by_species.items():
            if _match(sp, species_n) or _acr_hit(sp, acronyms):
                cnt += slot["n"]
                matched_sp.add(sp)
                if len(samples) < 5:
                    samples.extend(slot["samples"][:5 - len(samples)])
        fam_key = _canon(fam) if fam else ""
        if fam_key:
            for sp, _sample in _Idx.primers_by_family.get(fam_key, ()):
                if sp in matched_sp:
                    continue
                fcnt += 1
                if fcnt >= 8000:
                    break
        if cnt:
            S["primers"] = {"pairs": cnt, "family": fam, "family_pairs": fcnt,
                            "samples": samples, "link": "/primers/?q=" + name}
        elif fcnt:
            S["primers"] = {"pairs": 0, "family_fallback": fam,
                            "family_pairs": fcnt, "link": "/primers/?q=" + fam}
    except Exception:
        pass

    # ── vsirna ──────────────────────────────────────────────────────────────
    vs = [r for hay, abbr, r in _Idx.vsirna_hay
          if _match(hay, species_n) or _acr_hit(abbr, acronyms)]
    if vs:
        S["vsirna"] = {"records": len(vs),
                       "samples": [{k: r.get(k) for k in
                                    ("PVsiRNA_ID", "Plant_Scientific", "Virus_Abbr")}
                                   for r in vs[:5]]}

    # ── symptoms ────────────────────────────────────────────────────────────
    sym = [r for hay, r in _Idx.symptoms_hay if _match(hay, species_n)]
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
    ph = [r for hay, r in _Idx.gallery_hay if _match(hay, species_n)]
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
    for nl, c in _Idx.compounds_hay:
        if _match(nl, species_n) or _acr_hit(nl, acronyms):
            cps.append({"name": c.get("name"), "n_pairs": c.get("n_pairs")})
    if cps:
        S["compounds"] = {"hits": len(cps), "samples": cps[:MAX_LIST]}

    # ── papers (mentions in title/source fields) ───────────────────────────
    pap = [name for hay, name in _Idx.papers_hay
           if _match(hay, species_n) or _acr_hit(hay, acronyms)]
    if pap:
        S["papers"] = {"mentions": len(pap), "titles": pap[:8]}

    # ── related species (sibling ICTV species, excluded from counts) ───────
    rel = Counter()
    for k in related_n[:60]:
        if not (k.startswith(canon + " ") or (ident.get("ictv_species")
                and k.startswith(_canon(ident["ictv_species"]) + " "))):
            cnt_r = 0
            # cheap count against the precomputed paper-index haystacks
            for hay in _Idx.papers_ns_hay:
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
        if k == "hosts":
            try:
                return int(v.get("num_hosts") or 0)
            except (TypeError, ValueError):
                return 0
        if k == "related_species":
            return len(v.get("mentions") or [])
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
        # 2026-12-07: cache the empty result too; otherwise every hit on an
        # unknown name re-scans all module indexes (was ~3.9 s per request).
        _cache_put(cache_key, out)
        return out
    out["provenance"] = {
        "generated": time.strftime("%Y-%m-%d %H:%M"),
        "match_rule": ("species-form names (canonical / ictv latin / isolate "
                       "suffix / acronym); sibling species and satellites "
                       "excluded from species counts"),
        "datasets": {k: DATASETS[k] for k in S if k in DATASETS},
        "elapsed_local_ms": int((time.time() - t0) * 1000),
    }
    _cache_put(cache_key, out)
    return out
