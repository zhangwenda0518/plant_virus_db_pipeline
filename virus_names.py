# -*- coding: utf-8 -*-
"""Shared virus-name resolution for the Python backends.

One alias index (data/site/virus_aliases.json, built by
scripts/build_virus_alias_index.py) backs every server-side search so that
ICTV names, NCBI/common names and abbreviations all resolve to the same
species, and typos still find the right record.

Typical use in a Flask route::

    from virus_names import names
    terms = names.expand(q)          # SQL LIKE needles (ICTV + NCBI + abbr)
    ...
    if not rows:
        terms = names.close_terms(q)  # fuzzy fallback

The normalisation here must stay in sync with
scripts/build_virus_alias_index.py and src/web/site/lib/virus-search.js.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import threading
import unicodedata

_REPO_ROOT = os.path.dirname(os.path.abspath(__file__))
_CANDIDATES = (
    os.path.join(_REPO_ROOT, "data", "site", "virus_aliases.json"),
    "/opt/plant_virus_db/plant_virus_db_pipeline/data/site/virus_aliases.json",
)


def norm(name):
    """Case/punctuation-insensitive spelling used by every matcher."""
    if not name:
        return ""
    s = unicodedata.normalize("NFKD", str(name))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.casefold()
    s = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _ids_of(v):
    if v is None:
        return ()
    return (v,) if isinstance(v, int) else tuple(v)


class VirusNameIndex(object):
    """Alias lookup + fuzzy matching over the shared JSON index."""

    def __init__(self, path=None):
        self.path = path
        self.canon = []
        self.alias = {}
        self._canon_norm = {}
        self._loaded = False
        self._lock = threading.Lock()
        self._cache = {}

    # ------------------------------------------------------------- loading
    def load(self, path=None):
        if self._loaded:
            return self
        with self._lock:
            if self._loaded:
                return self
            target = path or self.path
            if not target:
                for cand in _CANDIDATES:
                    if os.path.exists(cand):
                        target = cand
                        break
            if not target or not os.path.exists(target):
                return self
            try:
                with open(target, encoding="utf-8") as fh:
                    doc = json.load(fh)
                self.canon = doc.get("canon") or []
                raw = doc.get("alias") or {}
                self.alias = {k: (v if isinstance(v, list) else [v]) for k, v in raw.items()}
                self._canon_norm = {norm(c): i for i, c in enumerate(self.canon) if norm(c)}
                self._loaded = True
                self.path = target
            except Exception:
                self._loaded = False
            return self

    @property
    def ready(self):
        return self._loaded

    # ------------------------------------------------------------ resolving
    def ids(self, text):
        """Canonical ids for one free-text cell (with qualifier stripping)."""
        if not self._loaded or not text:
            return []
        key = norm(text)
        if not key:
            return []
        hit = self.alias.get(key)
        if hit is None:
            stripped = key
            for _ in range(3):
                nxt = re.sub(r"\s*[\(\[\{][^\)\]\}]*[\)\]\}]\s*$", "", stripped)
                nxt = re.sub(r"\s+-\s+.*$", "", nxt)
                nxt = re.sub(r"\s+(isolate|strain|variant|pathotype)\b.*$", "", nxt)
                nxt = nxt.strip()
                if not nxt or nxt == stripped:
                    break
                stripped = nxt
                hit = self.alias.get(stripped)
                if hit is not None:
                    break
        return list(hit or ())

    def resolve(self, query, max_ids=400):
        """Alias ids + matched spellings for a user query."""
        key = norm(query)
        if not key:
            return [], []
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        ids, variants = set(), []
        # An exact canonical spelling must not drift to a neighbour species
        # through a shared/incorrect alias row.
        canon_id = self._canon_norm.get(key)
        exact = self.alias.get(key)
        if canon_id is not None:
            ids.add(canon_id)
            # alias rows for this spelling carry the NCBI/ICTV counterpart
            if exact:
                ids.update(exact)
            variants.append(key)
        elif exact:
            ids.update(exact)
            variants.append(key)
        elif len(key) >= 3:
            for k, v in self.alias.items():
                if key in k or key.replace(" ", "") in k.replace(" ", ""):
                    ids.update(v)
                    if len(variants) < 40:
                        variants.append(k)
                    if len(ids) > max_ids:
                        break
        if not ids and len(key) >= 5:
            for k in self.close_keys(key, 12):
                ids.update(self.alias.get(k) or ())
                variants.append(k)
        out = (sorted(ids), variants)
        if len(self._cache) > 500:
            self._cache.clear()
        self._cache[key] = out
        return out

    def likely_name(self, q):
        """Accessions/IDs ("NC_001234", "A0A123") must not trigger fuzzy names."""
        q = str(q or "").strip()
        if len(q) < 6 or re.search(r"\d", q):
            return False
        return bool(re.search(r"[A-Za-z一-鿿]", q))

    def close_keys(self, key, n=8, cutoff=0.78):
        """Fuzzy alias spellings ('tomato spoted wilt' -> the real key)."""
        if not self._loaded or not self.likely_name(key):
            return []
        pool = list(self.alias.keys())
        try:
            cand = difflib.get_close_matches(key, pool, n=max(n * 4, 20), cutoff=cutoff)
        except Exception:
            return []
        # For binomials the final epithet carries the species identity:
        # "tomatomaculi" may match "tomatomaculae", never "tomatoflavi".
        return [k for k in cand if _epithet_ok(key, k)][:n]

    def expand(self, query, limit=12):
        """Display spellings to use as SQL LIKE needles.

        Always includes the raw query; adds the canonical ICTV/NCBI names for
        every species the query resolves to, followed by its other known
        spellings (common names, Chinese names, abbreviations).  Canonical
        names are always added first so aliases can never crowd them out.
        """
        if not self._loaded or not query:
            return [query] if query else []
        ids, _ = self.resolve(query)
        out, seen = [], set()

        def add(v):
            v = (v or "").strip()
            k = norm(v)
            if not v or not k or k in seen:
                return
            seen.add(k)
            out.append(v)

        add(query)
        if len(out) >= limit or not ids:
            return out
        for i in ids:
            if len(out) >= limit:
                break
            if 0 <= i < len(self.canon):
                add(self.canon[i])
        if len(out) >= limit:
            return out

        idset = set(ids)
        candidates = [
            k for k, v in self.alias.items()
            if idset.intersection(_ids_of(v))
        ]

        def alias_rank(k):
            # Full virus names first, then Chinese names, then other
            # multi-word spellings; abbreviations and single-word epithets
            # go last so they cannot squeeze out useful names.
            is_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in k)
            words = k.split()
            looks_named = bool(re.search(r"(?:virus|viroid|satellite|phage|viridae)", k))
            if is_cjk:
                return (1, 0, len(k), k)
            if len(words) >= 2 and looks_named:
                return (0, len(words), len(k), k)
            if len(words) >= 2:
                return (2, len(words), len(k), k)
            if looks_named and len(k) >= 8:
                return (3, 0, len(k), k)
            return (4, 0, len(k), k)

        for k in sorted(candidates, key=alias_rank):
            if len(out) >= limit:
                break
            # Skip bare single-word aliases such as geographic isolate tags
            # ("brazil") that came from GenBank rows; they broaden LIKE search
            # far beyond the intended species.  Named single words (e.g.
            # "tobamovirus") and CJK names remain eligible above.
            words = k.split()
            if len(words) == 1:
                is_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in k)
                looks_named = bool(re.search(
                    r"(?:virus|viroid|satellite|phage|viridae)", k))
                if not is_cjk and not looks_named:
                    continue
            add(k)
        return out

    def close_terms(self, query, limit=8):
        """Fuzzy expansion used only when a literal search returned nothing."""
        if not self._loaded or not query:
            return []
        key = norm(query)
        out, seen = [], set()
        for k in self.close_keys(key, n=limit * 2):
            for i in self.alias.get(k, ()):
                if 0 <= i < len(self.canon):
                    name = self.canon[i]
                    nk = norm(name)
                    if nk and nk not in seen:
                        seen.add(nk)
                        out.append(name)
            if len(out) >= limit:
                break
        return out

    def aliases_for(self, name, limit=4):
        """Other spellings of the same species (for UI labels)."""
        ids = set(self.ids(name))
        if not ids:
            return []
        out = []
        for k, v in self.alias.items():
            if ids.intersection(v):
                if norm(name) == k:
                    continue
                out.append(k)
                if len(out) >= limit:
                    break
        return out

    # ------------------------------------------------------------- matching
    def matches(self, query, text):
        """True when `text` should be shown for `query` (alias + fuzzy)."""
        q = norm(query)
        if not q:
            return True
        t = norm(text)
        if not t:
            return False
        if q in t:
            return True
        if q.replace(" ", "") in t.replace(" ", ""):
            return True
        ids, _ = self.resolve(query)
        if ids:
            hit = set(self.ids(text))
            if hit.intersection(ids):
                return True
            if any(k in t for k in _variants_for(ids, self.alias, self.canon)[:8]):
                return True
        if re.search(r"\d", q):
            return False
        qt = q.split()
        tt = t.split()
        if len(qt) > 1:
            scores = [max([_token_score(token, x) for x in tt] or [0]) for token in qt]
            if all(sc > 0 for sc in scores) and (sum(scores) / len(scores)) >= 0.88:
                return True
        elif len(qt) == 1 and len(qt[0]) >= 5:
            if any(_token_score(qt[0], x) > 0 for x in tt):
                return True
        # Two binomials sharing a genus ("... tomatomaculae" vs "... tomatoflavi")
        # must not collapse through raw character overlap.
        if len(q.split()) >= 2 and len(t.split()) >= 2:
            return _similar(q, t) >= 0.9
        return _similar(q, t) >= (0.72 if len(q) >= 10 else 0.8)


def _epithet_ok(a, b):
    ta, tb = a.split(), b.split()
    # Only strict binomials (genus + epithet) carry identity in the last token;
    # common names ("tomato spotted wilt virus") are multi-word phrases.
    if len(ta) != 2 or len(tb) != 2:
        return True
    return difflib.SequenceMatcher(None, ta[-1], tb[-1]).ratio() >= 0.85


def _token_score(a, b):
    """0 = no match; higher is stronger. Used to reject neighbour-species typos."""
    if a == b:
        return 1.0
    if len(a) >= 3 and b.startswith(a):
        return 0.95
    if len(b) >= 4 and a.startswith(b):
        return 0.9
    if 5 <= len(a) <= 16:
        r = difflib.SequenceMatcher(None, a, b).ratio()
        # Distinguishing epithets ("tomatomaculae" vs "tomatoflavi") must not
        # collapse into one another: demand near-identity for longer tokens.
        if r >= (0.9 if len(a) >= 8 else 0.85):
            return r * 0.9
    return 0.0


def _similar(a, b):
    return difflib.SequenceMatcher(None, a, b).ratio()


def _variants_for(ids, alias, canon):
    out = []
    idset = set(ids)
    for i in ids:
        if 0 <= i < len(canon):
            out.append(norm(canon[i]))
    for k, v in alias.items():
        if idset.intersection(v):
            out.append(k)
        if len(out) >= 24:
            break
    return [x for x in out if x]


# Module-level singleton used by the web servers.
names = VirusNameIndex()
names.load()
