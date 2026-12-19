#!/usr/bin/env python3
"""Rebuild the disease-entity layer with precision gates (2026-11-03).

The audit ``src/knowledge/disease_entities/AUDIT.md`` measured 11.3% strict precision on
`data/site/disease_index.json` (17 supported / 150).  The dominant failure is
positional, not lexical: the disease name is usually matched *inside* the
virus name ("cowpea mosaic" in "Cowpea mosaic virus") and then attached to
another virus in the same sentence, or the same-sentence co-occurrence carries
no causal claim at all.

This script re-adjudicates every one of the 10,830 links in
``data/site/disease_index_scoped.json`` with seven gates and writes
``data/site/disease_index_validated.json``:

  G1  disease name must occur outside every virus-name mention
      (mask all virus spans, search the remaining text)
  G2  in a sentence with >=2 distinct viruses the linked virus must be the
      nearest mention to the disease name and within 80 characters
  G3  no sentence/clause break (period, semicolon, but, however) between the
      pair; a comma list of >=3 viruses is list context -> candidate
  G4  negative / comparative context near the pair -> candidate
  G5  name validity (too short, trailing hyphen/article, bare symptom word,
      generic phrase, audit-named "Clump" / "Papaya leaf curl-a")
  G6  source discipline: DPV main-virus page -> supported, DPV cross
      reference -> candidate, literature document co-occurrence -> candidate
  G7  ICTV scope: nonplant -> rejected, unknown -> candidate

Evidence is recovered as the *full source sentence* whenever possible
(audit recommendation 7): the 200-character snippet is mapped back to the
paper abstract (papers.json), the DPV markdown page, or the gallery caption.
Document-level links (match == "document") do not have a sentence claim, so
G1-G4 are not applied to them; G5/G6/G7 decide, exactly as the source audit
described DPV/EPPO document links.

Output contract
---------------
* ``data/site/disease_index_validated.json`` keeps the scoped disease records
  (including every ICTV field) and adds, per disease,
  ``viruses_supported`` / ``viruses_candidate`` /
  ``n_supported`` / ``n_candidate`` / ``n_rejected``.
* top-level ``viruses`` keeps *all* links, each carrying ``evidence_status``
  (supported / candidate / rejected), ``gate_reasons``, ``evidence_basis``
  and the recovered ``evidence_sentence``.
* ``src/knowledge/disease_entities/data/disease_validation.log`` records per-gate
  interception counts and the per-source supported rate.

Usage
-----
    C:/Python312/python.exe -I src/knowledge/disease_entities/build_diseases_validated.py
    C:/Python312/python.exe -I src/knowledge/disease_entities/build_diseases_validated.py --report
"""

from __future__ import annotations

import argparse
import collections
import datetime as _dt
import glob
import json
import os
import re
import sys
import tempfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent.parent.parent
# -I implies -P on Python >= 3.11, so make the sibling module importable
# explicitly instead of relying on the script directory being on sys.path.
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import build_diseases as BD  # noqa: E402  (shared lexicon / text helpers)

SCOPED = REPO_ROOT / "data/site/disease_index_scoped.json"
OUT_INDEX = REPO_ROOT / "data/site/disease_index_validated.json"
OUT_LOG = SCRIPT_DIR / "data/disease_validation.log"
PAPERS = REPO_ROOT / "src/knowledge/literature_tracker/data/papers.json"
EPPO_GALLERY = REPO_ROOT / "data/site/eppo_gallery.json"
DPV_GALLERY = REPO_ROOT / "data/site/dpv_gallery.json"

# Gate parameters (fixed, reproducible; documented in the log).
NEAREST_CHARS = 80      # G2 maximum disease<->virus character gap
NEG_WINDOW = 50         # G4 "adjacent" window around the pair
LIST_GAP = 60           # G3 maximum gap inside a comma/and virus list
MIN_NAME_CHARS = 4      # G5
DOC_CAP = 500           # evidence_sentence cap in the output

# G5 vocabulary -------------------------------------------------------------
BARE_SYMPTOM_WORDS = {"mosaic", "chlorosis", "necrosis", "stunting",
                      "leaf curl"}
GENERIC_NAMES = {"disease", "viral disease", "main disease", "virus disease",
                 "the disease", "diseases", "viral diseases", "the diseases"}
# Audit-named invalid entries (AUDIT.md section 3, "名称层 2 个无效").
AUDIT_INVALID_NAMES = {"clump", "papaya leaf curl-a", "papaya leaf curl a"}

# G6 / status vocabulary ----------------------------------------------------
HARD_REASONS = {
    "invalid_name",
    "nonplant_scope",
    "disease_only_inside_virus_name",
    "disease_absent_from_evidence",
    "multi_virus_ambiguous",
}
CANDIDATE_REASONS = {
    "unknown_scope",
    "clause_break",
    "list_context",
    "negative_or_comparison",
    "dpv_cross_reference",
    "document_cooccurrence",
    "dpv_page_unresolved",
    "name_not_independently_attested",
    "linked_virus_not_in_evidence",
}

GATE_LABELS = {
    "invalid_name": "G5 invalid name",
    "nonplant_scope": "G7 non-plant ICTV scope",
    "unknown_scope": "G7 unknown ICTV scope",
    "disease_only_inside_virus_name": "G1 disease only inside a virus name",
    "disease_absent_from_evidence": "G1 disease absent from evidence",
    "name_not_independently_attested": "G1 document link without an independent name occurrence",
    "multi_virus_ambiguous": "G2 multi-virus ambiguity / >80 chars",
    "clause_break": "G3 clause break between name and virus",
    "list_context": "G3 comma list of >=3 viruses",
    "negative_or_comparison": "G4 negative or comparative context",
    "dpv_cross_reference": "G6 DPV cross reference (not the page virus)",
    "dpv_page_unresolved": "G6 DPV page title could not be verified",
    "document_cooccurrence": "G6 literature document co-occurrence",
    "linked_virus_not_in_evidence": "G2 linked virus not located in the evidence sentence",
}

QUOTE = "\"'\u2018\u2019\u201c\u201d`\u00b4"


# --------------------------------------------------------------------------
# text helpers
# --------------------------------------------------------------------------
def norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


_NAME_RX_CACHE: dict[str, re.Pattern] = {}


def name_regex(name: str) -> re.Pattern:
    """Case-insensitive name regex; spaces and hyphens are interchangeable."""
    cached = _NAME_RX_CACHE.get(name)
    if cached is not None:
        return cached
    parts = [p for p in re.split(r"[\s\-\u2010\u2011\u2012\u2013\u2014]+", name)
             if p]
    body = r"[\s\-\u2010\u2011\u2012\u2013\u2014]+".join(
        re.escape(p) for p in parts)
    rx = re.compile(r"(?<![A-Za-z0-9])" + body + r"(?![A-Za-z0-9])", re.I)
    _NAME_RX_CACHE[name] = rx
    return rx


def mask_spans(text: str, spans) -> str:
    """Blank out character ranges, preserving offsets and length."""
    chars = list(text)
    for start, end in spans:
        for i in range(max(0, start), min(len(chars), end)):
            chars[i] = " "
    return "".join(chars)


def canon_virus(value: str) -> str:
    """Canonical comparison key for a virus label (drops strain suffix)."""
    text = BD._clean_virus_name(value or "")  # noqa: SLF001 (shared builder)
    text = text.lower().replace("\u2019", "'")
    text = re.sub(r"[\-\u2010\u2011\u2012\u2013\u2014_/]+", " ", text)
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    # plural / singular are the same virus for comparison purposes
    text = re.sub(r"\bviruses$", "virus", text)
    text = re.sub(r"\bviroids$", "viroid", text)
    text = re.sub(r"\bsatellites$", "satellite", text)
    return text


_ALIAS_TARGETS: dict[str, tuple[int, ...]] = {}


def load_alias_targets() -> None:
    """Load the shared alias -> ICTV species index used by the builder.

    Two labels are the same virus when both map to the same set of canonical
    species entries (e.g. "beet necrotic yellow vein virus" and
    "Benyvirus necrobetae").  This prevents a synonym pair in one sentence
    from being counted as two viruses by G2.
    """
    path = REPO_ROOT / "data/site/virus_aliases.json"
    if not path.exists():
        return
    doc = json.loads(path.read_text(encoding="utf-8"))
    for key, ids in (doc.get("alias") or {}).items():
        norm = canon_virus(str(key))
        if not norm:
            continue
        values = ids if isinstance(ids, list) else [ids]
        targets = tuple(sorted({int(v) for v in values
                                if isinstance(v, int)}))
        if targets:
            _ALIAS_TARGETS[norm] = targets


def virus_group(display: str) -> str:
    """Synonym-aware identity used for distinct-virus counting."""
    text = canon_virus(display)
    targets = _ALIAS_TARGETS.get(text)
    if targets:
        return "alias:" + ",".join(str(t) for t in targets)
    return "text:" + text


def virus_matches(display: str, linked: str) -> bool:
    """True when a lexicon mention denotes the linked virus.

    Equality after canonicalisation (spacing variants such as
    "pseudoyellows" / "pseudo yellows" included), or a prefix relation where
    the shorter canonical label is at least 8 characters.  Prefix-only (not
    token subset) keeps closely named species apart: Groundnut rosette virus
    vs Groundnut rosette assistor virus must not match.
    """
    a = canon_virus(display)
    b = canon_virus(linked)
    if not a or not b:
        return False
    if a == b or a.replace(" ", "") == b.replace(" ", ""):
        return True
    if _ALIAS_TARGETS and virus_group(display) == virus_group(linked):
        return True
    short, long = (a, b) if len(a) <= len(b) else (b, a)
    return len(short) >= 8 and long.startswith(short)


def gap(start_a: int, end_a: int, start_b: int, end_b: int) -> int:
    if end_a <= start_b:
        return start_b - end_a
    if end_b <= start_a:
        return start_a - end_b
    return 0


# --------------------------------------------------------------------------
# G5 name validity
# --------------------------------------------------------------------------
def invalid_name_reason(name: str) -> str | None:
    raw = norm_ws(name)
    low = raw.lower()
    if len(raw) < MIN_NAME_CHARS:
        return "invalid_name"
    if re.search(r"[\-\u2010\u2011\u2012\u2013\u2014]\s*[a-z]?$", raw, re.I):
        return "invalid_name"
    if low in BARE_SYMPTOM_WORDS:
        return "invalid_name"
    if low in GENERIC_NAMES or re.fullmatch(
            r"(?:the\s+)?(?:main\s+|viral\s+)?diseases?", low):
        return "invalid_name"
    if low in AUDIT_INVALID_NAMES:
        return "invalid_name"
    return None


# --------------------------------------------------------------------------
# virus mention matcher with character spans
# --------------------------------------------------------------------------
# The lexicon only knows names from DPV / symptom table / Ref.Info / aliases.
# Papers also use novel, informal or misspelled names ("Ageratum enation
# virus", "apple necrotic mosaic virus", "cassava mosaic virus disease").
# Such a phrase must still be masked by G1 and counted by G2, otherwise the
# disease name looks independent and is attached to a second virus.
# Any word ending in virus/viroid/satellite (tospovirus, potyvirus,
# begomoviruses, deltasatellite, ...), not only the bare noun.
_GENERIC_TAIL_RX = re.compile(
    r"(?<![A-Za-z0-9])(?:[A-Za-z]{2,20})?"
    r"(?:viruses|virus|viroids|viroid|satellites|satellite)"
    r"(?![A-Za-z0-9])", re.I)
_GENERIC_STOP = {
    "the", "a", "an", "this", "that", "these", "those", "such", "of", "and",
    "or", "with", "by", "for", "in", "on", "at", "from", "to", "than", "as",
    "is", "are", "was", "were", "be", "been", "being", "caused", "cause",
    "causes", "causing", "infected", "infecting", "infection", "detected",
    "detection", "using", "used", "against", "between", "including",
    "include", "includes", "while", "whereas", "but", "however", "also",
    "its", "their", "his", "her", "our", "your", "which", "who", "whom",
    "whose", "not", "no", "only", "both", "all", "any", "some", "more",
    "most", "less", "least", "very", "two", "three", "four", "five", "one",
    "first", "second", "third", "new", "novel", "different", "distinct",
    "related", "similar", "other", "another", "same", "was", "were", "has",
    "have", "had", "can", "could", "may", "might", "will", "would", "should",
    "within", "without", "among", "during", "after", "before", "under",
    "over", "into", "through", "upon", "per", "via", "vs", "versus",
}
_GENERIC_CONTENT_STOP = {
    "plant", "animal", "human", "rna", "dna", "ssrna", "dsrna", "mrna",
    "negative", "positive", "sense", "strand", "stranded", "helper",
    "associated", "unknown", "unclassified", "putative", "candidate",
    "recombinant", "chimeric", "mutant", "strain", "isolate", "variant",
    "type", "group", "species", "genus", "family", "member", "members",
}
_WORD_RX = re.compile(r"[A-Za-z][A-Za-z0-9'\u2019\-]*")


def generic_virus_mentions(text: str):
    """Heuristic spans for '* ... virus/viroid' phrases outside the lexicon."""
    out = []
    for tail in _GENERIC_TAIL_RX.finditer(text):
        picked = []
        pos = tail.start()
        for _ in range(6):
            j = pos
            while j > 0 and text[j - 1] in " \t\r\n\u2010\u2011\u2012\u2013-":
                j -= 1
            k = j
            while k > 0 and (text[k - 1].isalnum()
                             or text[k - 1] in "'\u2019"):
                k -= 1
            if k == j:
                break
            word = text[k:j]
            if word.lower() in _GENERIC_STOP:
                break
            picked.append((k, j, word))
            pos = k
        content = [w for _, _, w in picked
                   if w.lower() not in _GENERIC_CONTENT_STOP
                   and w.lower() not in _GENERIC_STOP]
        if len(content) < 2:
            continue
        start = picked[-1][0]
        out.append((start, tail.end(), "generic:" + canon_virus(text[start:tail.end()]),
                    text[start:tail.end()]))
    return out


class VirusSpanMatcher:
    """Token-bucketed phrase matcher that returns character spans."""

    def __init__(self, spellings, abbreviations):
        self.index: dict[str, list] = collections.defaultdict(list)
        self.abbr = dict(abbreviations or {})
        seen: set[str] = set()
        for name in spellings:
            low = BD.normalise_virus(name)
            if not low or low in seen or len(low) < 8:
                continue
            seen.add(low)
            parts = [re.escape(p) for p in
                     re.split(r"[\s\-\u2010\u2011\u2012\u2013\u2014]+", low)
                     if p]
            if len(parts) < 2:
                continue
            body = r"[\s\-\u2010\u2011\u2012\u2013\u2014]+".join(parts)
            # "banana streak viruses" must mask the same span as the
            # singular lexicon entry, otherwise the disease name looks
            # independent and gets attached to a second virus.
            if low.split()[-1] in {"virus", "viroid", "satellite"}:
                body += r"(?:s|es)?"
            rx = re.compile(r"(?<![0-9a-z])" + body + r"(?![0-9a-z])")
            for run in re.findall(r"[0-9a-z]+", low):
                if len(run) >= 2:
                    self.index[run].append((rx, low, name))
                    break

    def mentions(self, text: str):
        """Return non-overlapping (start, end, key, display) mentions."""
        low = text.lower()
        raw = []
        for token in set(re.findall(r"[0-9a-z]+", low)):
            for rx, key, display in self.index.get(token, ()):
                for m in rx.finditer(low):
                    raw.append((m.start(), m.end(), key, display))
        for m in re.finditer(r"(?<![A-Za-z0-9])[A-Za-z]{2,8}(?![A-Za-z0-9])",
                             text):
            key = m.group(0).lower()
            if key in self.abbr:
                raw.append((m.start(), m.end(), "abbr:" + key, self.abbr[key]))
        raw.extend(generic_virus_mentions(text))
        raw.sort(key=lambda x: (x[0], -(x[1] - x[0])))
        kept = []
        for start, end, key, display in raw:
            if any(not (end <= s2 or start >= e2) for s2, e2, _, _ in kept):
                continue
            kept.append((start, end, key, display))
        return kept


# --------------------------------------------------------------------------
# evidence corpus
# --------------------------------------------------------------------------
class Corpus:
    """Lazy source-text index used to recover the full evidence sentence."""

    def __init__(self):
        self.papers: dict[str, str] = {}
        self.dpv_text: dict[str, str] = {}
        self.dpv_title: dict[str, str] = {}
        self.dpv_gallery: dict[str, str] = {}
        self.eppo_gallery: dict[str, str] = {}
        self._sent_cache: dict[tuple[str, str], list[str]] = {}
        self._mention_cache: dict[str, list] = {}
        self.recovered = 0
        self.fallback = 0
        self.by_basis: collections.Counter = collections.Counter()

    # -- loading -----------------------------------------------------------
    def load(self, pmid_refs: set[str], dpv_refs: set[str],
             dpv_photo_ids: set[str], eppo_photo_ids: set[str]) -> None:
        self._load_papers(pmid_refs)
        self._load_dpv(dpv_refs)
        self._load_dpv_gallery(dpv_photo_ids)
        self._load_eppo_gallery(eppo_photo_ids)

    def _load_papers(self, refs: set[str]) -> None:
        if not PAPERS.exists():
            return
        doc = json.loads(PAPERS.read_text(encoding="utf-8"))
        rows = doc.get("papers", []) if isinstance(doc, dict) else doc
        for row in rows:
            pmid = str(row.get("pmid") or "")
            if pmid not in refs:
                continue
            title = row.get("title") or ""
            abstract = row.get("abstract") or ""
            self.papers[pmid] = f"{title}. {abstract}"
        del doc

    def _load_dpv(self, refs: set[str]) -> None:
        for path in sorted(glob.glob(str(REPO_ROOT / BD.DPV_MD_GLOB))):
            p = Path(path)
            if refs and p.name not in refs:
                continue
            raw = p.read_text(encoding="utf-8", errors="replace")
            head = re.search(r"^#\s+(.+)$", raw, re.MULTILINE)
            self.dpv_title[p.name] = head.group(1).strip() if head else ""
            self.dpv_text[p.name] = raw

    def _load_dpv_gallery(self, photo_ids: set[str]) -> None:
        if not DPV_GALLERY.exists():
            return
        rows = json.loads(DPV_GALLERY.read_text(encoding="utf-8"))
        for row in rows:
            pid = str(row.get("photo_id") or "")
            if pid and (not photo_ids or pid in photo_ids):
                self.dpv_gallery[pid] = row.get("caption") or ""

    def _load_eppo_gallery(self, photo_ids: set[str]) -> None:
        if not EPPO_GALLERY.exists():
            return
        rows = json.loads(EPPO_GALLERY.read_text(encoding="utf-8"))
        for row in rows:
            pid = str(row.get("photo_id") or "")
            if pid and (not photo_ids or pid in photo_ids):
                self.eppo_gallery[pid] = row.get("caption") or ""

    # -- sentence recovery -------------------------------------------------
    def sentences(self, kind: str, key: str, text: str) -> list[str]:
        cache_key = (kind, key)
        cached = self._sent_cache.get(cache_key)
        if cached is not None:
            return cached
        sents = BD.split_sentences(BD.clean_source_text(text))
        self._sent_cache[cache_key] = sents
        return sents

    def recover(self, kind: str, key: str, text: str,
                snippet: str) -> tuple[str | None, list[str]]:
        sents = self.sentences(kind, key, text)
        sn = norm_ws(snippet).lower()
        if not sn:
            return None, sents
        probe = sn[:60]
        for sent in sents:
            ns = norm_ws(sent).lower()
            if ns.startswith(probe) or (len(probe) >= 35
                                        and probe[:35] in ns):
                return sent, sents
        return None, sents

    def mentions(self, matcher: VirusSpanMatcher, text: str) -> list:
        cached = self._mention_cache.get(text)
        if cached is not None:
            return cached
        result = matcher.mentions(text)
        self._mention_cache[text] = result
        return result


def resolve_evidence(link: dict, corpus: Corpus) -> tuple[str, str]:
    """Return (evidence_text, basis) for one link."""
    source = link.get("source") or ""
    ref = str(link.get("ref") or "")
    snippet = link.get("snippet") or ""
    match = str(link.get("match") or "")

    if source == "literature_pvtext" and ref in corpus.papers:
        sent, _ = corpus.recover("paper", ref, corpus.papers[ref], snippet)
        if sent:
            return sent, "full_sentence"
        corpus.fallback += 1
        return snippet, "snippet"

    if source == "DPV":
        if ref in corpus.dpv_text:
            sent, _ = corpus.recover("dpv", ref, corpus.dpv_text[ref], snippet)
            if sent:
                return sent, "full_sentence"
        elif ref.startswith("dpv:"):
            pid = ref[4:]
            cap = corpus.dpv_gallery.get(pid)
            if cap:
                sent, _ = corpus.recover("dpvgal", pid, cap, snippet)
                if sent:
                    return sent, "full_sentence"
        corpus.fallback += 1
        return snippet, "snippet"

    if source == "EPPO_gallery" and ref.startswith("eppo_gallery:"):
        pid = ref.split(":", 1)[1]
        cap = corpus.eppo_gallery.get(pid)
        if cap:
            sent, _ = corpus.recover("eppogal", pid, cap, snippet)
            if sent:
                return sent, "full_sentence"
        corpus.fallback += 1
        return snippet, "snippet"

    # antivirals "literature" and any unknown source: the snippet already is
    # the evidence sentence.
    return snippet, "snippet"


# --------------------------------------------------------------------------
# gates
# --------------------------------------------------------------------------
NEG_RX = re.compile(
    # negative / absence
    r"\b(?:not\s+detected|not\s+found|not\s+present|not\s+associated"
    r"|not\s+caused|not\s+infected|not\s+react|not\s+tested|not\s+observed"
    r"|did\s+not|does\s+not|do\s+not|was\s+not|were\s+not|cannot|can\s+not"
    r"|none|absence|absent|free\s+of|negative\s+for)\b"
    # comparison / phylogenetic relation
    r"|\b(?:compared\s+with|compared\s+to|whereas|unlike|closely\s+related"
    r"|related\s+to|similar\s+to|distinct\s+from|different\s+from"
    r"|divergent\s+from|phylogenetic(?:ally)?|closest\s+relationship"
    r"|sequence\s+(?:identity|similarity))\b"
    r"|\bno\b(?!\.)"
    r"|\bnegative\b(?!\s*[\-\u2013]|\s+(?:stranded|sense|strand|ssrna|dsrna))",
    re.I,
)
CLAUSE_BREAK_RX = re.compile(
    r";|\b(?:but|however)\b|(?<=[a-z0-9])\.\s+[A-Z]", re.I)


def _list_context(evidence: str, mentions) -> bool:
    """True when >=3 distinct viruses are joined as a comma/and list."""
    ordered = sorted(mentions, key=lambda m: (m[0], m[1]))
    run = []
    for mention in ordered:
        if not run:
            run = [mention]
            continue
        prev = run[-1]
        between = evidence[prev[1]:mention[0]]
        if (len(between) <= LIST_GAP
                and re.fullmatch(r"[\s,;/&()\-\u2013]*(?:and|or)?"
                                 r"[\s,;/&()\-\u2013]*", between, re.I)):
            run.append(mention)
        else:
            if len({virus_group(m[3]) for m in run}) >= 3:
                return True
            run = [mention]
    return len({virus_group(m[3]) for m in run}) >= 3


def _nearest(evidence: str, name_hit, mentions, linked: str):
    """Return (gap, compatible, mention) for the nearest virus mention."""
    best = None
    for mention in mentions:
        distance = gap(name_hit[0], name_hit[1], mention[0], mention[1])
        if best is None or distance < best[0]:
            best = (distance, virus_matches(mention[3], linked), mention)
    return best


def evaluate_link(disease: dict, link: dict, evidence: str, basis: str,
                  matcher: VirusSpanMatcher, corpus: Corpus) -> dict:
    """Apply G1-G7 and return status / reasons / diagnostics."""
    name = disease["name"]
    reasons: list[str] = []

    # G5 first: an invalid name cannot be published no matter the evidence.
    invalid = invalid_name_reason(name)
    if invalid:
        return {"status": "rejected", "reasons": ["invalid_name"],
                "basis": basis, "primary": "invalid_name",
                "gap": None, "viruses": 0}

    # G7 ICTV plant scope.
    scope = (link.get("virus_scope") or "unknown")
    if scope == "nonplant":
        return {"status": "rejected", "reasons": ["nonplant_scope"],
                "basis": basis, "primary": "nonplant_scope",
                "gap": None, "viruses": 0}
    if scope == "unknown":
        reasons.append("unknown_scope")

    is_document = str(link.get("match") or "") == "document"

    # Document links carry a document-level claim, not a sentence claim.
    # G1-G2 are not applied (a DPV caption may not repeat the page virus),
    # but when the recovered evidence sentence names BOTH the disease and the
    # linked virus, the G3/G4 context checks still apply: a caption that says
    # "RBDV does not cause bushy dwarf disease" must not stay supported.
    if is_document:
        d_mentions = corpus.mentions(matcher, evidence)
        d_hits = [(m.start(), m.end())
                  for m in name_regex(name).finditer(evidence)]
        d_linked = [m for m in d_mentions
                    if virus_matches(m[3], link.get("virus") or "")]
        d_best = None
        if d_hits and d_linked:
            for hit in d_hits:
                for mention in d_linked:
                    distance = gap(hit[0], hit[1], mention[0], mention[1])
                    if d_best is None or distance < d_best[0]:
                        d_best = (distance, hit, mention)
        if d_best is not None:
            distance, hit, mention = d_best
            if hit[1] <= mention[0]:
                between = evidence[hit[1]:mention[0]]
            elif mention[1] <= hit[0]:
                between = evidence[mention[1]:hit[0]]
            else:
                between = ""
            if CLAUSE_BREAK_RX.search(between):
                reasons.append("clause_break")
            d_distinct = {virus_group(m[3]) for m in d_mentions}
            if len(d_distinct) >= 3 and _list_context(evidence, d_mentions):
                reasons.append("list_context")
            windows = []
            for start, end in ((hit[0], hit[1]), (mention[0], mention[1])):
                windows.append(evidence[max(0, start - NEG_WINDOW):
                                        min(len(evidence), end + NEG_WINDOW)])
            if any(NEG_RX.search(w) for w in windows):
                reasons.append("negative_or_comparison")
        source = link.get("source") or ""
        if source == "DPV":
            reason = _dpv_page_reason(link, corpus)
            if reason:
                reasons.append(reason)
        elif source == "literature_pvtext":
            reasons.append("document_cooccurrence")
        return _finish(reasons, basis,
                       d_best[0] if d_best is not None else None,
                       len(d_mentions))

    # ---- sentence link ---------------------------------------------------
    mentions = corpus.mentions(matcher, evidence)

    # G1: the disease name must survive masking every virus mention.
    raw_hits = [(m.start(), m.end()) for m in name_regex(name).finditer(evidence)]
    masked = mask_spans(evidence, [(m[0], m[1]) for m in mentions])
    independent = [(m.start(), m.end())
                   for m in name_regex(name).finditer(masked)]

    if not independent:
        if raw_hits:
            return {"status": "rejected",
                    "reasons": ["disease_only_inside_virus_name"],
                    "basis": basis, "primary": "disease_only_inside_virus_name",
                    "gap": None, "viruses": len(mentions)}
        # The recovered sentence can be a different sentence than the one the
        # snippet was clipped from; fall back to the snippet before rejecting.
        if basis == "full_sentence":
            return {"status": "retry_snippet", "reasons": [],
                    "basis": "snippet", "primary": None, "gap": None,
                    "viruses": len(mentions)}
        return {"status": "rejected", "reasons": ["disease_absent_from_evidence"],
                "basis": basis, "primary": "disease_absent_from_evidence",
                "gap": None, "viruses": len(mentions)}

    linked = link.get("virus") or ""
    distinct = {virus_group(m[3]) for m in mentions}

    # G2: multi-virus sentences require the linked virus to be the nearest
    # mention to an independent disease-name occurrence, within 80 chars.
    chosen = None
    if len(distinct) >= 2:
        compatible = [m for m in mentions if virus_matches(m[3], linked)]
        if not compatible:
            return {"status": "rejected", "reasons": ["multi_virus_ambiguous"],
                    "basis": basis, "primary": "multi_virus_ambiguous",
                    "gap": None, "viruses": len(distinct)}
        support_pair = None
        for hit in independent:
            nearest = _nearest(evidence, hit, mentions, linked)
            if nearest is None:
                continue
            distance, is_linked, mention = nearest
            if distance > NEAREST_CHARS or not is_linked:
                continue
            if support_pair is None or distance < support_pair[0]:
                support_pair = (distance, hit, mention)
        if support_pair is None:
            return {"status": "rejected", "reasons": ["multi_virus_ambiguous"],
                    "basis": basis, "primary": "multi_virus_ambiguous",
                    "gap": None, "viruses": len(distinct)}
        chosen = support_pair
    else:
        # Single-virus sentence: G2 passes, but the linked virus must still
        # be locatable in the evidence; otherwise the builder matched a name
        # fragment (e.g. "Johnsongrass mosaic virus" inside "Iranian
        # johnsongrass mosaic virus") and the pair is only a candidate.
        if not any(virus_matches(m[3], linked) for m in mentions):
            reasons.append("linked_virus_not_in_evidence")
        best = None
        for hit in independent:
            nearest = _nearest(evidence, hit, mentions, linked)
            if nearest is None:
                continue
            distance, _is_linked, mention = nearest
            if best is None or distance < best[0]:
                best = (distance, hit, mention)
        if best is not None:
            chosen = best

    # G3: clause break and comma-list context.
    if chosen is not None:
        distance, hit, mention = chosen
        if hit[1] <= mention[0]:
            between = evidence[hit[1]:mention[0]]
        elif mention[1] <= hit[0]:
            between = evidence[mention[1]:hit[0]]
        else:
            between = ""
        if CLAUSE_BREAK_RX.search(between):
            reasons.append("clause_break")
    if len(distinct) >= 3 and _list_context(evidence, mentions):
        reasons.append("list_context")

    # G4: negative / comparative context adjacent to the pair.
    if chosen is not None:
        _distance, hit, mention = chosen
        windows = []
        for start, end in ((hit[0], hit[1]), (mention[0], mention[1])):
            windows.append(evidence[max(0, start - NEG_WINDOW):
                                    min(len(evidence), end + NEG_WINDOW)])
        if any(NEG_RX.search(w) for w in windows):
            reasons.append("negative_or_comparison")

    # G6: source discipline.
    source = link.get("source") or ""
    if source == "DPV":
        reason = _dpv_page_reason(link, corpus)
        if reason:
            reasons.append(reason)

    return _finish(reasons, basis,
                   chosen[0] if chosen else None, len(distinct))


def _dpv_page_reason(link: dict, corpus: Corpus) -> str | None:
    """G6 for DPV: a link is supported only from the page's own virus page."""
    ref = str(link.get("ref") or "")
    virus = link.get("virus") or ""
    if ref in corpus.dpv_text:
        title = (corpus.dpv_title.get(ref) or "").strip()
        if not title:
            return "dpv_page_unresolved"
        return None if virus_matches(title, virus) else "dpv_cross_reference"
    if ref.startswith("dpv:"):
        slug = ref[4:].lower()
        slug = re.sub(r"[\-\u2010-\u2015_]+", "_", slug)
        wanted = re.sub(r"[\s\-\u2010-\u2015_]+", "_",
                        virus.lower()).strip("_")
        if wanted and slug.startswith(wanted):
            return None
        return "dpv_cross_reference"
    return "dpv_page_unresolved"


def _finish(reasons: list[str], basis: str, distance, n_viruses) -> dict:
    hard = [r for r in reasons if r in HARD_REASONS]
    if hard:
        status = "rejected"
        primary = hard[0]
    elif reasons:
        status = "candidate"
        primary = reasons[0]
    else:
        status = "supported"
        primary = None
    return {"status": status, "reasons": reasons, "basis": basis,
            "primary": primary, "gap": distance, "viruses": n_viruses}


# --------------------------------------------------------------------------
# build
# --------------------------------------------------------------------------
def _collect_refs(diseases: list[dict]):
    pmid_refs, dpv_refs, dpv_ids, eppo_ids = set(), set(), set(), set()
    for disease in diseases:
        for link in disease.get("viruses", []):
            source = link.get("source") or ""
            ref = str(link.get("ref") or "")
            if source == "literature_pvtext":
                pmid_refs.add(ref)
            elif source == "DPV":
                if ref.startswith("dpv:"):
                    dpv_ids.add(ref[4:])
                elif ref:
                    dpv_refs.add(ref)
            elif source == "EPPO_gallery" and ref.startswith("eppo_gallery:"):
                eppo_ids.add(ref.split(":", 1)[1])
    return pmid_refs, dpv_refs, dpv_ids, eppo_ids


def build() -> dict:
    scoped = json.loads(SCOPED.read_text(encoding="utf-8"))
    diseases = scoped.get("diseases") or []
    generated = _dt.datetime.now(_dt.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")

    print(f"building virus lexicon ...", flush=True)
    spellings, abbreviations = BD.build_virus_lexicon(REPO_ROOT)
    load_alias_targets()
    matcher = VirusSpanMatcher(spellings, abbreviations)
    print(f"  spellings={len(spellings)} abbreviations={len(abbreviations)}",
          flush=True)

    pmid_refs, dpv_refs, dpv_ids, eppo_ids = _collect_refs(diseases)
    print(f"loading evidence corpora (papers={len(pmid_refs)}, "
          f"dpv_pages={len(dpv_refs)}, dpv_captions={len(dpv_ids)}, "
          f"eppo_captions={len(eppo_ids)}) ...", flush=True)
    corpus = Corpus()
    corpus.load(pmid_refs, dpv_refs, dpv_ids, eppo_ids)

    gate_counts: collections.Counter = collections.Counter()
    status_counts: collections.Counter = collections.Counter()
    source_counts: dict[str, collections.Counter] = collections.defaultdict(
        collections.Counter)
    basis_counts: collections.Counter = collections.Counter()
    retry_count = 0

    out_diseases = []
    for i, disease in enumerate(diseases, 1):
        annotated = []
        supported = []
        candidate = []
        n_rejected = 0
        for link in disease.get("viruses", []):
            evidence, basis = resolve_evidence(link, corpus)
            result = evaluate_link(disease, link, evidence, basis,
                                   matcher, corpus)
            if result["status"] == "retry_snippet":
                # recovered sentence did not contain the name at all; the
                # snippet is the original 200-char evidence.
                retry_count += 1
                evidence = link.get("snippet") or ""
                basis = "snippet"
                result = evaluate_link(disease, link, evidence, basis,
                                       matcher, corpus)
            status = result["status"]
            if status == "retry_snippet":  # defensive: never expected
                status = "rejected"
                result["reasons"] = ["disease_absent_from_evidence"]
                result["primary"] = "disease_absent_from_evidence"

            row = dict(link)
            row["evidence_status"] = status
            row["gate_reasons"] = list(result["reasons"])
            row["evidence_basis"] = result["basis"]
            row["evidence_sentence"] = norm_ws(evidence)[:DOC_CAP]
            annotated.append(row)

            status_counts[status] += 1
            basis_counts[result["basis"]] += 1
            source = link.get("source") or "unknown"
            source_counts[source][status] += 1
            for reason in result["reasons"]:
                gate_counts[reason] += 1
            if status == "rejected" and result["primary"]:
                gate_counts["primary:" + result["primary"]] += 1
            if status == "supported":
                supported.append(row)
            elif status == "candidate":
                candidate.append(row)
            else:
                n_rejected += 1

        record = dict(disease)
        record["viruses"] = annotated
        record["viruses_supported"] = supported
        record["viruses_candidate"] = candidate
        record["n_supported"] = len(supported)
        record["n_candidate"] = len(candidate)
        record["n_rejected"] = n_rejected
        out_diseases.append(record)
        if i % 100 == 0:
            print(f"  {i}/{len(diseases)} diseases ...", flush=True)

    links_total = sum(status_counts.values())
    diseases_with_supported = sum(
        1 for d in out_diseases if d["n_supported"] > 0)
    by_source = {}
    for source, counts in sorted(source_counts.items()):
        total = sum(counts.values())
        sup = counts.get("supported", 0)
        by_source[source] = {
            "links": total,
            "supported": sup,
            "candidate": counts.get("candidate", 0),
            "rejected": counts.get("rejected", 0),
            "supported_rate": round(sup / total, 4) if total else None,
        }

    reject_top = [
        [reason, count]
        for reason, count in gate_counts.most_common()
        if reason.startswith("primary:") and count
    ]
    reject_top = [[r.split(":", 1)[1], c] for r, c in reject_top][:10]

    stats = {
        "diseases": len(out_diseases),
        "links_total": links_total,
        "supported": status_counts.get("supported", 0),
        "candidate": status_counts.get("candidate", 0),
        "rejected": status_counts.get("rejected", 0),
        "diseases_with_supported": diseases_with_supported,
        "by_source_supported": by_source,
        "gate_reject_top10": reject_top,
        "precision_note": (
            "supported = link passes G1-G7 with no downgrade: the disease "
            "name occurs outside every virus-name mention in the full source "
            "sentence, the linked virus is locatable in that sentence and is "
            "the nearest virus mention (<=80 characters) when the sentence "
            "names >=2 distinct viruses (synonyms grouped through the shared "
            "alias index), no clause break "
            "or negative/comparative context intervenes, the ICTV scope is "
            "plant, and the source is a DPV main-virus page / sentence-level "
            "literature evidence. candidate = document-level co-occurrence, "
            "unknown ICTV scope, clause break, list context, negative or "
            "comparative context, or DPV cross-reference; candidate is not "
            "published as a confirmed virus-disease relation. rejected = "
            "invalid name, non-plant scope, disease name found only inside a "
            "virus name, or multi-virus ambiguity. Evidence is the full "
            "source sentence recovered from papers.json / DPV markdown / "
            "gallery captions (audit recommendation 7), not the 200-character "
            "clip. Counts are a rule-based evidence tier, not a substitute "
            "for manual curation."
        ),
    }

    payload = dict(scoped)
    payload["generated"] = generated
    payload["stats"] = stats
    payload["validation"] = {
        "build": "src/knowledge/disease_entities/build_diseases_validated.py",
        "input": "data/site/disease_index_scoped.json",
        "gates": ["G1", "G2", "G3", "G4", "G5", "G6", "G7"],
        "params": {
            "nearest_chars": NEAREST_CHARS,
            "negative_window": NEG_WINDOW,
            "list_gap": LIST_GAP,
            "min_name_chars": MIN_NAME_CHARS,
        },
        "alias_targets": len(_ALIAS_TARGETS),
        "evidence_recovered": sum(
            1 for d in out_diseases for link in d["viruses"]
            if link["evidence_basis"] == "full_sentence"),
        "evidence_fallback": sum(
            1 for d in out_diseases for link in d["viruses"]
            if link["evidence_basis"] == "snippet"),
        "snippet_retries": retry_count,
        "gate_counts": {
            GATE_LABELS.get(reason, reason): count
            for reason, count in sorted(gate_counts.items())
            if not reason.startswith("primary:")
        },
        "status_by_source": by_source,
    }
    payload["diseases"] = out_diseases
    return payload


# --------------------------------------------------------------------------
# output
# --------------------------------------------------------------------------
def write_json_atomic(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp",
                               dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=1)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def write_atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp",
                               dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def build_log(payload: dict) -> str:
    stats = payload["stats"]
    val = payload.get("validation", {})
    lines = []
    lines.append("disease link validation log (precision gates G1-G7)")
    lines.append(f"generated: {payload.get('generated')}")
    lines.append(f"input:  data/site/disease_index_scoped.json")
    lines.append(f"output: data/site/disease_index_validated.json")
    lines.append("")
    lines.append("== totals ==")
    lines.append(f"diseases            : {stats['diseases']}")
    lines.append(f"links_total         : {stats['links_total']}")
    lines.append(f"supported           : {stats['supported']}")
    lines.append(f"candidate           : {stats['candidate']}")
    lines.append(f"rejected            : {stats['rejected']}")
    lines.append(f"diseases_with_supported: {stats['diseases_with_supported']}")
    lines.append(f"evidence full_sentence : {val.get('evidence_recovered')}")
    lines.append(f"evidence snippet       : {val.get('evidence_fallback')}")
    lines.append(f"snippet retries        : {val.get('snippet_retries')}")
    lines.append("")
    lines.append("== gate interception counts (any firing; primary excludes "
                 "secondary candidate reasons) ==")
    gate_counts = val.get("gate_counts", {})
    rejected_primary, candidate_primary = _primary_counts(payload)
    for label in GATE_LABELS.values():
        total = gate_counts.get(label, 0)
        if total:
            lines.append(f"{label:62s} any={total}")
    lines.append("-- rejected primary reason --")
    for label, count in sorted(rejected_primary.items(), key=lambda kv: -kv[1]):
        lines.append(f"{label:62s} rejected={count}")
    lines.append("-- candidate primary reason --")
    for label, count in sorted(candidate_primary.items(), key=lambda kv: -kv[1]):
        lines.append(f"{label:62s} candidate={count}")
    lines.append("")
    lines.append("== supported rate by source ==")
    lines.append(f"{'source':20s} {'links':>7s} {'supported':>9s} "
                 f"{'candidate':>9s} {'rejected':>8s} {'sup_rate':>9s}")
    for source, row in stats["by_source_supported"].items():
        rate = row["supported_rate"]
        rate_s = "n/a" if rate is None else f"{rate * 100:.2f}%"
        lines.append(f"{source:20s} {row['links']:7d} {row['supported']:9d} "
                     f"{row['candidate']:9d} {row['rejected']:8d} "
                     f"{rate_s:>9s}")
    lines.append("")
    lines.append("== rejected top10 (primary reason) ==")
    for reason, count in stats["gate_reject_top10"]:
        lines.append(f"{reason:40s} {count}")
    lines.append("")
    lines.append("== gate definitions ==")
    lines.append("G1 disease name outside all virus-name mentions (mask spans)")
    lines.append("G2 >=2 distinct viruses -> linked virus nearest and <=80 chars")
    lines.append("G3 no period/semicolon/but/however between pair; >=3-virus "
                 "comma list -> candidate")
    lines.append("G4 negative / absence / comparative context adjacent to the "
                 "pair -> candidate (not detected, no, absence, negative, "
                 "did/does not, none; compared with, whereas, unlike, related "
                 "to, similar to, distinct/different from, phylogenetic, "
                 "closest relationship, sequence identity)")
    lines.append("G5 name <4 chars, trailing hyphen/article, bare symptom "
                 "word, generic phrase, audit-named invalid -> rejected")
    lines.append("G6 DPV main-virus page -> supported, DPV cross-reference -> "
                 "candidate, literature document -> candidate")
    lines.append("G7 nonplant scope -> rejected, unknown scope -> candidate")
    lines.append("")
    lines.append("notes:")
    lines.append("- document links (match=document) have no sentence claim; "
                 "G1-G2 are not applied. G3/G4 are applied only when the "
                 "recovered evidence names BOTH the disease and the linked "
                 "virus (e.g. a caption that says 'RBDV does not cause bushy "
                 "dwarf disease' becomes candidate); G5/G6/G7 decide the rest.")
    lines.append("- evidence is the recovered full source sentence; the "
                 "200-char snippet is used only as fallback.")
    g1_rejects = dict(stats["gate_reject_top10"]).get(
        "disease_only_inside_virus_name", 0)
    g1_share = (g1_rejects / stats["links_total"] * 100
                if stats["links_total"] else 0.0)
    lines.append(
        f"- G1 masks every virus mention, not only the linked virus (audit "
        f"P1). This is the dominant gate: {g1_rejects}/{stats['links_total']} "
        f"links ({g1_share:.1f}%) have the disease name only inside a virus "
        f"name, which is why supported is well below the audit's 447-link "
        f"extrapolation.")
    lines.append("- virus mentions include unlisted/novel '* virus' phrases "
                 "and genus words (tospovirus, potyvirus, begomoviruses, "
                 "deltasatellite) detected by a generic phrase rule; synonyms "
                 "are grouped through data/site/virus_aliases.json.")
    lines.append("- names 'Leaf roll', 'Leaf pucker', 'Frog Skin' / 'Frogskin' "
                 "are kept: they are real disease names (the audit asked for "
                 "manual review, not deletion).")
    lines.append("- only the two audit-named invalid names ('Clump', "
                 "'Papaya leaf curl-a') and structural invalid names are "
                 "rejected by G5.")
    return "\n".join(lines) + "\n"


def _primary_counts(payload: dict):
    rejected: collections.Counter = collections.Counter()
    candidate: collections.Counter = collections.Counter()
    for disease in payload["diseases"]:
        for link in disease["viruses"]:
            status = link["evidence_status"]
            if status not in ("rejected", "candidate"):
                continue
            reasons = link.get("gate_reasons") or []
            hard = [r for r in reasons if r in HARD_REASONS]
            if hard:
                rejected[GATE_LABELS.get(hard[0], hard[0])] += 1
            elif reasons and status == "candidate":
                candidate[GATE_LABELS.get(reasons[0], reasons[0])] += 1
    return rejected, candidate


# --------------------------------------------------------------------------
# reporting
# --------------------------------------------------------------------------
def print_report(payload: dict, supported_samples: int = 10,
                 rejected_samples: int = 5) -> None:
    stats = payload["stats"]
    print("\n" + "=" * 78)
    print("STATS")
    print("=" * 78)
    print(json.dumps(stats, ensure_ascii=False, indent=1))

    support_rows = [(d, link) for d in payload["diseases"]
                    for link in d["viruses_supported"]]
    print("\n" + "=" * 78)
    print(f"SUPPORTED SAMPLES ({supported_samples})")
    print("=" * 78)
    # Required composition: 2 DPV + 2 EPPO_gallery, then literature.  Prefer
    # a causal/association cue and distinct diseases so the samples show the
    # strongest evidence rather than the first lexical match.
    causal_rx = re.compile(
        r"\b(caused by|cause[sd]?|causal agent|etiological agent|associated "
        r"with|infect(?:ed|ion) (?:by|with)|induced by|incited by|responsible "
        r"for|transmitted by|leads? to|results? in|induces?|agent of|"
        r"attributed to)\b", re.I)

    def rank(item):
        disease, link = item
        evidence = link.get("evidence_sentence") or ""
        return (0 if causal_rx.search(evidence) else 1,
                disease["disease_id"], link["virus"])

    picks = []
    used_diseases = set()
    for source in ("DPV", "EPPO_gallery"):
        rows = sorted((r for r in support_rows if r[1]["source"] == source),
                      key=rank)
        taken = 0
        for item in rows:
            if item[0]["disease_id"] in used_diseases:
                continue
            used_diseases.add(item[0]["disease_id"])
            picks.append(item)
            taken += 1
            if taken >= 2:
                break
    picked_ids = {id(item) for item in picks}
    remaining = sorted(
        (r for r in support_rows
         if id(r) not in picked_ids and r[1]["source"] not in
         ("DPV", "EPPO_gallery")), key=rank)
    for item in remaining:
        if len(picks) >= supported_samples:
            break
        if item[0]["disease_id"] in used_diseases:
            continue
        used_diseases.add(item[0]["disease_id"])
        picks.append(item)
    # Top up if there were too few distinct diseases.
    for item in remaining:
        if len(picks) >= supported_samples:
            break
        if item not in picks:
            picks.append(item)
    for disease, link in picks[:supported_samples]:
        print(f"- {disease['name']}  [{disease['disease_id']}]  "
              f"-> {link['virus']}  ({link['source']}, "
              f"{link.get('virus_scope')})")
        print(f"    {norm_ws(link.get('evidence_sentence'))[:300]}")
        print(f"    basis={link.get('evidence_basis')} "
              f"reasons={link.get('gate_reasons')}")

    rejected = [(d, link) for d in payload["diseases"]
                for link in d["viruses"]
                if link["evidence_status"] == "rejected"]
    print("\n" + "=" * 78)
    print(f"REJECTED SAMPLES ({rejected_samples})")
    print("=" * 78)
    # Spread the rejected samples across primary reasons and diseases.
    seen_reason = set()
    seen_disease = set()
    ordered = []
    for item in rejected:
        reasons = item[1].get("gate_reasons") or []
        key = reasons[0] if reasons else "?"
        if key not in seen_reason:
            seen_reason.add(key)
            ordered.append(item)
            seen_disease.add(item[0]["disease_id"])
    for item in rejected:
        if item[0]["disease_id"] in seen_disease:
            continue
        seen_disease.add(item[0]["disease_id"])
        ordered.append(item)
    for disease, link in ordered[:rejected_samples]:
        print(f"- {disease['name']}  [{disease['disease_id']}]  "
              f"-> {link['virus']}  ({link['source']})")
        print(f"    reason={link.get('gate_reasons')}  "
              f"scope={link.get('virus_scope')}")
        print(f"    {norm_ws(link.get('evidence_sentence'))[:260]}")


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", action="store_true",
                        help="rebuild in memory, print stats/samples, do not write")
    parser.add_argument("--supported-samples", type=int, default=10)
    parser.add_argument("--rejected-samples", type=int, default=5)
    args = parser.parse_args(argv)

    payload = build()
    print_report(payload, args.supported_samples, args.rejected_samples)
    if not args.report:
        write_json_atomic(OUT_INDEX, payload)
        write_atomic_text(OUT_LOG, build_log(payload))
        print(f"\nwrote {OUT_INDEX.relative_to(REPO_ROOT)}")
        print(f"wrote {OUT_LOG.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
