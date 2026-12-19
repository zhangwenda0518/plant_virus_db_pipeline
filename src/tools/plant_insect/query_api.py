# -*- coding: utf-8 -*-
"""Query engine shared by /vector/api/* and the static entity-page builder.

The merged virus-card file is ~7 MB.  The page used to download all of it and
filter in JavaScript.  This module moves filtering, pagination, aggregation and
transmission normalisation to the server so the browser only receives the
current page (plus a compact facet/dictionary payload).

Design constraints:
  * Python 3.8 (the production gunicorn runs 3.8).
  * No third-party dependencies beyond Flask's request dict.
  * Behaviour must stay compatible with the former client-side filters:
      - free text matches the same haystack (names / family / genus /
        vectors / hosts / WUR notes / LIT evidence quotes);
      - host terms are expanded through data/site/host_analysis/host_name_bridge.tsv
        (tomato <-> Solanum lycopersicum);
      - comma/semicolon/pipe inside one field means OR, fields combine with AND.
"""
from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
from collections import Counter, OrderedDict
from pathlib import Path

# ── transmission taxonomy ───────────────────────────────────────────────────
# Three orthogonal layers.  Raw strings in the source data mix all three
# ("Circulative, Persistent Non-Propagative Transmission"), so each card gets
# canonical labels and the UI can filter/aggregate on a stable vocabulary.
# Needles are already in ``norm_text`` form (lower case, punctuation → space).
TX_PERSISTENCE = [
    ("Non-persistent", ("non persistent", "nonpersistent")),
    ("Semi-persistent", ("semi persistent", "semipersistent")),
    ("Persistent", ("persistent", "circulative")),
]
TX_MECHANISM = [
    ("Non-circulative", ("non circulative", "noncirculative")),
    ("Circulative", ("circulative",)),
    ("Non-propagative", ("non propagative", "nonpropagative", "non multiplicative")),
    ("Propagative", ("propagative", "multiplicative")),
]
TX_ROUTE = [
    ("Seed-borne", ("seed borne", "seedborne", "seed transmission")),
    ("Sap-transmissible", ("sap transmissible", "sap transmission")),
    ("Vegetative propagation", ("vegetative propagation", "vegetatively propagated")),
    ("Soil-borne", ("soil borne", "soilborne")),
    ("Water-borne", ("water borne", "waterborne")),
    ("Pollen", ("pollen",)),
    ("Graft", ("graft", "grafting")),
    ("Dodder", ("dodder", "cuscuta")),
]
TX_GROUP = {}
for _label, _ in TX_PERSISTENCE:
    TX_GROUP[_label] = "Persistence"
for _label, _ in TX_MECHANISM:
    TX_GROUP[_label] = "Mechanism"
for _label, _ in TX_ROUTE:
    TX_GROUP[_label] = "Route"
TX_ORDER = [x[0] for x in TX_PERSISTENCE] + [x[0] for x in TX_MECHANISM] + [x[0] for x in TX_ROUTE]


def norm_text(value) -> str:
    """Same normalisation as src/web/site/lib/virus-search.js."""
    s = unicodedata.normalize("NFKD", str(value or ""))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.lower()
    s = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def split_terms(value):
    return [x.strip() for x in re.split(r"[,;|]", str(value or "")) if x.strip()]


def _norm_terms(value):
    return [norm_text(x) for x in split_terms(value) if norm_text(x)]


def classification_labels(strings):
    """Map raw transmission strings to the fixed canonical vocabulary.

    The source strings mix positive and negative forms ("persistent" vs
    "non-persistent", "seed-borne" vs "not seed-borne"), and sometimes pack
    several clauses into one string ("not seed borne; sap transmissible").
    Negation is therefore evaluated per clause, and the negative tests win.
    """
    clauses = []
    for value in strings:
        # Comma is a clause separator for WUR notes; the mode phrases
        # ("Circulative, Persistent-Propagative") still parse correctly when
        # split, because each phrase is checked independently.
        for part in re.split(r"[,;|]", str(value or "")):
            part = norm_text(part)
            if part:
                clauses.append(part)

    out = []

    def clause_has(pattern):
        return any(re.search(pattern, clause) for clause in clauses)

    def clause_positive(pattern, negative):
        return any(
            re.search(pattern, clause) and not re.search(negative, clause)
            for clause in clauses
        )

    # ── persistence ────────────────────────────────────────────────────
    if clause_has(r"\b(?:non|not|no)[\s-]*persistent\b"):
        out.append("Non-persistent")
    elif clause_has(r"\bsemi[\s-]*persistent\b"):
        out.append("Semi-persistent")
    elif clause_positive(
        r"\bpersistent\b", r"\b(?:non|not|no)[\s-]*persistent\b"
    ):
        out.append("Persistent")
    elif clause_positive(
        r"\bcirculative\b", r"\b(?:non|not|no)[\s-]*circulative\b"
    ):
        # Circulative transmission is normally persistent, but only when the
        # source says so positively; "non-circulative" must not imply it.
        out.append("Persistent")

    # ── mechanism ──────────────────────────────────────────────────────
    if clause_has(r"\b(?:non|not|no)[\s-]*circulative\b"):
        out.append("Non-circulative")
    elif clause_positive(
        r"\bcirculative\b", r"\b(?:non|not|no)[\s-]*circulative\b"
    ):
        out.append("Circulative")

    if clause_has(
        r"\b(?:non|not|no)[\s-]*(?:propagative|multiplicative)\b"
    ):
        out.append("Non-propagative")
    elif clause_positive(
        r"\b(?:propagative|multiplicative)\b",
        r"\b(?:non|not|no)[\s-]*(?:propagative|multiplicative)\b",
    ):
        # "Propagative reproduction (bulbs)" / "propagative grafting" are
        # plant-propagation language, not virus replication in a vector.
        plant_context = r"\b(?:bulb|bulbs|tuber|tubers|reproduction|vegetative|grafting|graft)\b"
        vector_context = r"\b(?:vector|insect|aphid|whitefly|thrips|hopper|mite|nematode|beetle)\b"
        if not any(
            re.search(r"\b(?:propagative|multiplicative)\b", clause)
            and re.search(plant_context, clause)
            and not re.search(vector_context, clause)
            for clause in clauses
        ):
            out.append("Propagative")

    # ── route ──────────────────────────────────────────────────────────
    route_patterns = {
        "Seed-borne": r"\bseed[\s-]*(?:borne|born|transmitted|transmission)\b",
        "Sap-transmissible": r"\bsap[\s-]*(?:transmissible|transmitted|transmission)\b",
        "Vegetative propagation": r"\bvegetative(?:ly)?[\s-]*propagat\w*",
        "Soil-borne": r"\bsoil[\s-]*(?:borne|born|transmitted|transmission)\b",
        "Water-borne": r"\bwater[\s-]*(?:borne|born|transmitted|transmission)\b",
        "Pollen": r"\bpollen\b",
        "Graft": r"\bgraft(?:ing|ed)?\b",
        "Dodder": r"\bdodder\b|\bcuscuta\b",
    }
    for label, pattern in route_patterns.items():
        hit = False
        for clause in clauses:
            if not re.search(pattern, clause):
                continue
            if re.search(r"\b(?:non|not|no|without)\b", clause):
                continue
            hit = True
            break
        if hit:
            out.append(label)

    return [x for x in TX_ORDER if x in out]


def _card_transmission_raw(card):
    vals = []
    vals.extend(card.get("transmission_modes") or [])
    vals.extend(card.get("transmission_categories") or [])
    vals.extend(card.get("transmission_routes") or [])
    wur = card.get("wur") or {}
    if wur.get("transmission_notes"):
        vals.append(wur["transmission_notes"])
    for ref in wur.get("refs") or []:
        if ref.get("means"):
            vals.append(ref["means"])
    return vals


def _card_virus_names(card):
    names = [card.get("canonical_name") or "", card.get("ictv_name") or ""]
    names.extend(card.get("matched_names") or [])
    # de-duplicate while preserving order
    out, seen = [], set()
    for name in names:
        key = norm_text(name)
        if key and key not in seen:
            seen.add(key)
            out.append(name)
    return out


def _name_variants(value):
    """Full name plus progressively shorter prefixes.

    Strain/isolate suffixes are common in the merged cards
    ("Cucumber mosaic virus (CMV) strain ZMBJ-CMV", "Barley yellow dwarf
    virus MAV").  The base species name is a prefix, so dropping trailing
    tokens lets us resolve the card to the same canonical virus and expose
    both its NCBI and ICTV names.
    """
    n = norm_text(value)
    if not n:
        return []
    tokens = n.split()
    return [" ".join(tokens[:i]) for i in range(len(tokens), 1, -1)]


def _card_haystack(card):
    parts = [
        card.get("canonical_name") or "",
        card.get("ictv_name") or "",
        card.get("family") or "",
        card.get("genus") or "",
        " ".join(card.get("vectors") or []),
        " ".join(card.get("hosts") or []),
    ]
    wur = card.get("wur") or {}
    parts.extend([wur.get("vector_label") or "", wur.get("transmission_notes") or ""])
    for ref in wur.get("refs") or []:
        parts.extend([ref.get("title") or "", ref.get("means") or ""])
    for edge in (card.get("lit") or {}).get("edges") or []:
        parts.extend([edge.get("target") or "", edge.get("evidence") or ""])
    return norm_text(" ".join(parts))


def _public_card(card):
    out = {k: v for k, v in card.items() if not str(k).startswith("_")}
    # canonical transmission labels (persistence / mechanism / route)
    out["transmission_normalized"] = card.get("_tx") or []
    # NCBI / ICTV / synonym names resolved for this card (for tooltips + detail)
    out["virus_names"] = sorted(card.get("_display_names") or [])[:16]
    out["ictv_name_resolved"] = card.get("_ictv_resolved") or card.get("ictv_name") or ""
    return out


class QueryEngine:
    def __init__(self, cards, host_bridge_path=None, alias_path=None, ref_path=None):
        # shallow copy: _prepare() adds private index keys, and the original
        # merged list is still served by the legacy /vector/data/merged route.
        self.cards = [dict(card) for card in (cards or [])]
        self.host_map = self._load_host_bridge(host_bridge_path)
        self.alias_map, self.canon_names, self.reverse_aliases = self._load_aliases(alias_path)
        self.virus_ref, self.ictv_names = self._load_virus_ref(ref_path)
        self._prepare()

    # ── indexes ────────────────────────────────────────────────────────────
    @staticmethod
    def _load_host_bridge(path):
        out = {}
        if not path or not Path(path).exists():
            return out
        with open(path, encoding="utf-8", errors="replace", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                raw = (row.get("target_raw") or "").strip()
                resolved = (row.get("resolved_host") or "").strip()
                if raw and resolved:
                    out[norm_text(raw)] = resolved
        return out

    @staticmethod
    def _load_aliases(path):
        alias_map, canon_names, reverse = {}, {}, {}
        if not path or not Path(path).exists():
            return alias_map, canon_names, reverse
        try:
            with open(path, encoding="utf-8") as fh:
                doc = json.load(fh)
        except Exception:
            return alias_map, canon_names, reverse
        canon = doc.get("canon") or []
        for i, name in enumerate(canon):
            canon_names.setdefault(norm_text(name), name)
        for key, value in (doc.get("alias") or {}).items():
            ids = value if isinstance(value, list) else [value]
            names = []
            for idx in ids:
                if isinstance(idx, int) and 0 <= idx < len(canon):
                    names.append(canon[idx])
            if not names:
                continue
            key_norm = norm_text(key)
            alias_map.setdefault(key_norm, []).extend(names)
            # reverse: canonical name -> every alias that points at it
            for name in names:
                reverse.setdefault(norm_text(name), set()).add(key_norm)
        return alias_map, canon_names, reverse

    @staticmethod
    def _load_virus_ref(path):
        """NCBI ↔ ICTV species bridge from data/site/Plant_Virus_Ref.Info.tsv.

        The merged cards do not always carry both names (and strain cards
        often carry only an NCBI string).  The reference table has
        Species_NCBI / Species_ICTV / Virus name(s) / VMR_Species, so one row
        links all naming systems for 8,700+ sequences.
        """
        out, ictv_names = {}, set()
        if not path or not Path(path).exists():
            return out, ictv_names
        try:
            with open(path, encoding="utf-8", errors="replace", newline="") as fh:
                reader = csv.DictReader(fh, delimiter="\t")
                for row in reader:
                    ictv_raw = (row.get("Species_ICTV") or "").strip()
                    if ictv_raw:
                        ictv_names.add(norm_text(ictv_raw))
                    names = []
                    for col in ("Species_NCBI", "Species_ICTV", "Virus name(s)",
                                "VMR_Species", "Species_Canonical"):
                        value = (row.get(col) or "").strip()
                        if not value:
                            continue
                        for part in re.split(r"[;|]", value):
                            part = part.strip()
                            if part and part not in names:
                                names.append(part)
                    if not names:
                        continue
                    keys = {norm_text(n) for n in names}
                    for key in keys:
                        out.setdefault(key, set()).update(names)
        except (OSError, ValueError):
            return out, ictv_names
        return out, ictv_names

    def canon_host(self, host):
        return self.host_map.get(norm_text(host), host)

    def _prepare(self):
        for idx, card in enumerate(self.cards):
            card["_i"] = idx
            names = _card_virus_names(card)
            vnorm = {norm_text(x) for x in names}
            alias_norm = set()
            display = set(names)
            # Expand each surface name (and its strain-stripped prefixes)
            # through the alias index: a card called "Tomato spotted wilt
            # virus" must also answer to the ICTV name
            # "Orthotospovirus tomatomaculae", and a strain card must resolve
            # to the same species.  Reverse aliases add synonyms (including
            # Chinese names) for exact-match queries.
            for name in names:
                # Exact NCBI ↔ ICTV bridge first (covers strain names such as
                # "Barley yellow dwarf virus MAV" → "Luteovirus mavhordei").
                for ref_name in self.virus_ref.get(norm_text(name)) or ():
                    vnorm.add(norm_text(ref_name))
                    display.add(ref_name)
                for candidate in _name_variants(name):
                    targets = self.alias_map.get(candidate)
                    if not targets:
                        continue
                    vnorm.add(candidate)
                    for canonical in targets:
                        cn = norm_text(canonical)
                        vnorm.add(cn)
                        display.add(canonical)
                        alias_norm.update(self.reverse_aliases.get(cn) or ())
            card["_vnorm"] = vnorm
            card["_alias_norm"] = alias_norm
            card["_display_names"] = display
            # a display-ready ICTV name even when the card only carried NCBI
            ictv_resolved = card.get("ictv_name") or ""
            if not ictv_resolved:
                for candidate in sorted(display):
                    if norm_text(candidate) in self.ictv_names:
                        ictv_resolved = candidate
                        break
            card["_ictv_resolved"] = ictv_resolved
            hosts = card.get("hosts") or []
            card["_host_raw"] = [norm_text(x) for x in hosts]
            card["_host_canon"] = {norm_text(self.canon_host(x)) for x in hosts}
            card["_vec_hay"] = norm_text(" ".join(
                (card.get("vectors") or [])
                + (card.get("vector_categories") or [])
                + (card.get("vector_orders") or [])
            ))
            raw_tx = _card_transmission_raw(card)
            card["_tx"] = classification_labels(raw_tx)
            card["_tx_hay"] = norm_text(" ".join(raw_tx + card["_tx"]))
            card["_hay"] = _card_haystack(card)
            card["_tier"] = _tier(card)

    # ── matching ───────────────────────────────────────────────────────────
    def _virus_hit(self, card, terms):
        for term in terms:
            resolved = self.alias_map.get(term)
            if resolved:
                # Known multi-word name: require a canonical / synonym match
                # instead of substring, otherwise "Cucumber mosaic virus" also
                # returns "Wild cucumber mosaic virus".
                if any(norm_text(x) in card["_vnorm"] for x in resolved):
                    return True
                if term in card["_alias_norm"]:
                    return True
                # Single generic tokens ("tobacco", "virus", "plum") are often
                # aliases by accident; keep substring type-ahead for them.
                if " " not in term and any(term in name for name in card["_vnorm"]):
                    return True
                continue
            # Unknown / partial query: substring fallback for type-ahead.
            if term and any(term in name for name in card["_vnorm"]):
                return True
        return False

    def _host_hit(self, card, terms):
        for term in terms:
            resolved = norm_text(self.host_map.get(term, term))
            if resolved and resolved in card["_host_canon"]:
                return True
            if any(term in raw for raw in card["_host_raw"]):
                return True
        return False

    def filter(self, params):
        """Return cards matching the request parameters (GET args or dict)."""
        get = params.get if hasattr(params, "get") else lambda k, d=None: params.get(k, d)

        q = norm_text(get("q") or "")
        v_terms = _norm_terms(get("virus") or "")
        h_terms = _norm_terms(get("host") or "")
        e_terms = _norm_terms(get("vector") or "")
        t_terms = _norm_terms(get("transmission") or get("mode") or "")
        tnorm_terms = {norm_text(x) for x in split_terms(get("tnorm") or "")}
        fam = (get("fam") or "").strip()
        srcf = (get("srcf") or "").strip()
        vecf = (get("vecf") or "").strip()
        tmodef = (get("tmodef") or "").strip()
        evf = (get("evf") or "").strip()

        out = []
        for card in self.cards:
            sources = card.get("sources") or []
            if fam and card.get("family") != fam:
                continue
            if srcf == "curated" and not ("VH" in sources or "WUR" in sources):
                continue
            if srcf == "vh" and "VH" not in sources:
                continue
            if srcf == "wur" and "WUR" not in sources:
                continue
            if srcf == "lit" and "LIT" not in sources:
                continue
            if srcf == "vhonly" and "".join(sources) != "VH":
                continue
            if srcf == "wuronly" and "".join(sources) != "WUR":
                continue
            if srcf == "litonly" and "".join(sources) != "LIT":
                continue
            if srcf == "litaudit" and not (card.get("lit_audit") or {}).get("n_edges"):
                continue
            if vecf and vecf not in (card.get("vector_categories") or []) and vecf not in (card.get("vector_orders") or []):
                continue
            if tmodef and tmodef not in (card.get("transmission_categories") or []) and tmodef not in (card.get("transmission_routes") or []):
                continue
            if evf:
                statuses = []
                for rel in card.get("relationships") or []:
                    statuses.extend(rel.get("evidence_statuses") or [])
                if evf not in [(x or "").strip() or "legacy_unverified" for x in statuses]:
                    continue
            if v_terms and not self._virus_hit(card, v_terms):
                continue
            if h_terms and not self._host_hit(card, h_terms):
                continue
            if e_terms and not any(t in card["_vec_hay"] for t in e_terms):
                continue
            if t_terms and not any(t in card["_tx_hay"] for t in t_terms):
                continue
            if tnorm_terms and not (tnorm_terms & {norm_text(x) for x in card["_tx"]}):
                continue
            if q:
                if q not in card["_hay"] and not self._virus_hit(card, [q]):
                    continue
            out.append(card)
        out.sort(key=lambda c: (c["_tier"], (c.get("canonical_name") or "").lower()))
        return out

    # ── aggregation ────────────────────────────────────────────────────────
    def aggregate(self, cards, dim, limit=120):
        buckets = {}
        for card in cards:
            if dim == "host":
                pairs = [(self.canon_host(h), h) for h in (card.get("hosts") or [])]
            elif dim == "vector":
                pairs = [(v, v) for v in (card.get("vectors") or [])]
            else:
                pairs = [(x, x) for x in card.get("_tx") or []]
            seen = set()
            for key, raw in pairs:
                key = str(key or "").strip()
                if not key:
                    continue
                lk = norm_text(key)
                if lk in seen:
                    continue
                seen.add(lk)
                bucket = buckets.get(key)
                if bucket is None:
                    bucket = buckets[key] = {
                        "name": key, "n": 0, "viruses": [], "fam": {}, "vec": {},
                        "host": {}, "mode": {}, "alias": {}, "group": TX_GROUP.get(key, ""),
                    }
                bucket["n"] += 1
                if raw and raw != key:
                    bucket["alias"][raw] = bucket["alias"].get(raw, 0) + 1
                name = card.get("canonical_name")
                if name and len(bucket["viruses"]) < 3 and name not in bucket["viruses"]:
                    bucket["viruses"].append(name)
                if card.get("family"):
                    bucket["fam"][card["family"]] = bucket["fam"].get(card["family"], 0) + 1
                for v in card.get("vectors") or []:
                    bucket["vec"][v] = bucket["vec"].get(v, 0) + 1
                for h in card.get("hosts") or []:
                    h2 = self.canon_host(h)
                    bucket["host"][h2] = bucket["host"].get(h2, 0) + 1
                for m in card.get("transmission_categories") or []:
                    bucket["mode"][m] = bucket["mode"].get(m, 0) + 1

        group_order = {"Persistence": 0, "Mechanism": 1, "Route": 2}

        def sort_key(item):
            return (group_order.get(item.get("group") or "", 9), -item["n"], item["name"].lower())

        entities = sorted(buckets.values(), key=sort_key)
        return {"dim": dim, "entity_total": len(entities), "entities": entities[:limit]}

    # ── charts ─────────────────────────────────────────────────────────────
    @staticmethod
    def _top(counter, n):
        return OrderedDict(sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[:n])

    def charts(self, cards):
        sources, vcat, tx = Counter(), Counter(), Counter()
        heat = Counter()
        cats_all = Counter()
        for card in cards:
            sources["+".join(card.get("sources") or []) or "—"] += 1
            cats = list(card.get("vector_categories") or []) + list(card.get("vector_orders") or [])
            for c in cats:
                vcat[c] += 1
                cats_all[c] += 1
            for t in card.get("_tx") or []:
                tx[t] += 1
            for c in cats[:3]:
                for t in card.get("_tx") or []:
                    heat[(c, t)] += 1
        x = list(self._top(cats_all, 12).keys())
        y = [t for t in TX_ORDER if t in tx][:12]
        z = [[heat.get((c, t), 0) for c in x] for t in y]
        return {
            "source": dict(sources),
            "vcat": dict(self._top(vcat, 15)),
            "transmission": dict(self._top(tx, 15)),
            "heat": {"x": x, "y": y, "z": z},
        }

    # ── meta (facets + datalist dictionaries) ──────────────────────────────
    def meta(self):
        fam, vcats, vorders, tcats, routes, evs = Counter(), Counter(), Counter(), Counter(), Counter(), Counter()
        viruses, hosts, vectors, transmissions = Counter(), Counter(), Counter(), Counter()
        for card in self.cards:
            if card.get("family"):
                fam[card["family"]] += 1
            for x in card.get("vector_categories") or []:
                vcats[x] += 1
            for x in card.get("vector_orders") or []:
                vorders[x] += 1
            for x in card.get("transmission_categories") or []:
                tcats[x] += 1
            for x in card.get("transmission_routes") or []:
                routes[x] += 1
            for rel in card.get("relationships") or []:
                for s in rel.get("evidence_statuses") or []:
                    evs[(s or "").strip() or "legacy_unverified"] += 1
            for name in (card.get("_display_names") or _card_virus_names(card)):
                viruses[name] += 1
            seen_hosts = set()
            for h in card.get("hosts") or []:
                h2 = self.canon_host(h)
                key = norm_text(h2)
                if key in seen_hosts:
                    continue
                seen_hosts.add(key)
                hosts[h2] += 1
            for v in (card.get("vectors") or []) + (card.get("vector_categories") or []) + (card.get("vector_orders") or []):
                vectors[v] += 1
            for t in card.get("_tx") or []:
                transmissions[t] += 1

        def pairs(counter, cap=6000):
            return [[k, v] for k, v in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[:cap]]

        return {
            "stats": {
                "cards": len(self.cards),
                "hosts": len(hosts),
                "vectors": len(vectors),
                "transmission_labels": len(transmissions),
            },
            "facets": {
                "fam": dict(self._top(fam, 200)),
                "vecf": {
                    "WUR VectorCategory": dict(self._top(vcats, 100)),
                    "VH VectorOrder": dict(self._top(vorders, 100)),
                },
                "tmodef": {
                    "VH Mechanism": dict(self._top(tcats, 100)),
                    "WUR Route": dict(self._top(routes, 100)),
                },
                "tnorm": dict((k, transmissions[k]) for k in TX_ORDER if transmissions.get(k)),
                "evidence": dict(self._top(evs, 10)),
            },
            "dictionaries": {
                "virus": pairs(viruses, 8000),
                "host": pairs(hosts, 4000),
                "vector": pairs(vectors, 1200),
                "transmission": [[k, transmissions[k]] for k in TX_ORDER if transmissions.get(k)],
            },
            "taxonomy": {
                "order": TX_ORDER,
                "group": TX_GROUP,
            },
        }

    # ── export ─────────────────────────────────────────────────────────────
    @staticmethod
    def _clean(value):
        return re.sub(r"[\t\r\n]+", " ", str(value or "")).strip()

    def export_tsv(self, cards, level="cards", dim=None):
        buf = io.StringIO()
        buf.write("\ufeff")
        if level == "triplets":
            buf.write("virus\tvector\tvector_order\thost\ttransmission\t"
                      "evidence_statuses\tdoi\n")
            for card in cards:
                for rel in card.get("relationships") or []:
                    dois = list(rel.get("doi_insect_all") or []) + list(rel.get("doi_transmission_all") or [])
                    seen = []
                    for d in dois:
                        if d and d not in seen:
                            seen.append(d)
                    buf.write("\t".join([
                        self._clean(card.get("canonical_name")),
                        self._clean(rel.get("vector")),
                        self._clean(rel.get("vector_order")),
                        self._clean(rel.get("host")),
                        self._clean(rel.get("transmission_mode")),
                        self._clean(",".join(rel.get("evidence_statuses") or [])),
                        self._clean(",".join(seen)),
                    ]) + "\n")
            return buf.getvalue()

        if level == "agg":
            buf.write("entity\tgroup\tn_viruses\ttop_viruses\trelated_families\t"
                      "related_vectors\trelated_hosts\tmerged_aliases\n")
            dims = [dim] if dim in ("host", "vector", "transmission") else ["host", "vector", "transmission"]
            for dim in dims:
                agg = self.aggregate(cards, dim)
                for e in agg["entities"]:
                    top = lambda obj, n=5: ", ".join(f"{k} ({v})" for k, v in sorted((obj or {}).items(), key=lambda kv: -kv[1])[:n])
                    buf.write("\t".join([
                        self._clean(e["name"]), dim, str(e["n"]),
                        self._clean(", ".join(e["viruses"])),
                        self._clean(top(e["fam"], 5)), self._clean(top(e["vec"], 5)),
                        self._clean(top(e["host"], 5)), self._clean(top(e["alias"], 5)),
                    ]) + "\n")
            return buf.getvalue()

        buf.write("virus\tictv_name\tfamily\tgenus\tvectors\thosts\t"
                  "transmission_raw\ttransmission_normalized\tsources\t"
                  "vh_triplets\tlit_edges\twur_refs\tdois\n")
        for card in cards:
            wur = card.get("wur") or {}
            lit = card.get("lit") or {}
            dois = []
            for rel in card.get("relationships") or []:
                for d in (rel.get("doi_insect_all") or []) + (rel.get("doi_transmission_all") or []):
                    if d and d not in dois:
                        dois.append(d)
            for ref in wur.get("refs") or []:
                d = ref.get("doi")
                if d and d not in dois:
                    dois.append(d)
            raw = _card_transmission_raw(card)
            buf.write("\t".join([
                self._clean(card.get("canonical_name")),
                self._clean(card.get("ictv_name")),
                self._clean(card.get("family")),
                self._clean(card.get("genus")),
                self._clean("; ".join(card.get("vectors") or [])),
                self._clean("; ".join(card.get("hosts") or [])),
                self._clean("; ".join(dict.fromkeys(raw))),
                self._clean("; ".join(card.get("_tx") or [])),
                self._clean("+".join(card.get("sources") or [])),
                str(len(card.get("relationships") or [])),
                str(lit.get("n_edges") or 0),
                str(wur.get("ref_count") or len(wur.get("refs") or [])),
                self._clean(", ".join(dois)),
            ]) + "\n")
        return buf.getvalue()

    # ── response builder ───────────────────────────────────────────────────
    def query(self, params, base_stats=None):
        cards = self.filter(params)
        total = len(cards)
        try:
            page = max(1, int(params.get("page") or 1))
        except Exception:
            page = 1
        try:
            ps = min(200, max(10, int(params.get("ps") or 50)))
        except Exception:
            ps = 50
        pages = max(1, (total + ps - 1) // ps)
        page = min(page, pages)
        start = (page - 1) * ps
        view = (params.get("view") or "virus").strip()
        if view not in ("virus", "host", "vector", "transmission"):
            view = "virus"

        tier_counts = Counter(c["_tier"] for c in cards)
        evidence = Counter()
        for card in cards:
            for rel in card.get("relationships") or []:
                for s in rel.get("evidence_statuses") or []:
                    evidence[(s or "").strip() or "legacy_unverified"] += 1

        result = {
            "total": total,
            "filtered_from": len(self.cards),
            "page": page,
            "pages": pages,
            "ps": ps,
            "view": view,
            "tier_counts": {str(k): v for k, v in tier_counts.items()},
            "triplets": sum(len(c.get("relationships") or []) for c in cards),
            "lit_edges": sum((c.get("lit") or {}).get("n_edges") or 0 for c in cards),
            "lit_audit_edges": sum((c.get("lit_audit") or {}).get("n_edges") or 0 for c in cards),
            "lit_audit_pairs": sum((c.get("lit_audit") or {}).get("n_pairs") or 0 for c in cards),
            "lit_only": tier_counts.get(6, 0),
            "evidence": dict(evidence),
            "charts": self.charts(cards),
        }
        if view == "virus":
            result["cards"] = [_public_card(c) for c in cards[start:start + ps]]
            result["agg"] = None
        else:
            result["cards"] = []
            result["agg"] = self.aggregate(cards, view)
        if base_stats:
            result["stats"] = base_stats
        return result


def _tier(card):
    sources = set(card.get("sources") or [])
    vh, wur, lit = "VH" in sources, "WUR" in sources, "LIT" in sources
    if vh and wur and lit:
        return 0
    if vh and wur:
        return 1
    if vh and lit:
        return 2
    if vh:
        return 3
    if wur and lit:
        return 4
    if wur:
        return 5
    return 6
