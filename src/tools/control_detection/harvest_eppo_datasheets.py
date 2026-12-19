#!/usr/bin/env python3
"""Harvest EPPO Global Database datasheets for the 123 pipeline virus codes
and extract *sentence-level* evidence for the seven control categories that
currently have zero coverage in data/site/control_index.json:

    quarantine, certification, inspection, diagnostic_protocol,
    sampling, visual_inspection, pathway_risk_control

Accuracy contract
-----------------
* Every emitted record carries a verbatim sentence from the datasheet body
  (``evidence_class = "datasheet_quote"``) plus the section it came from.
  Nothing is inferred from a virus name, a host list, or a bibliography.
* Navigation text is never evidence: parsing starts at the datasheet
  ``<h1>`` ("EPPO Datasheet: ...") and stops before the
  "How to cite this datasheet?" block, so menu entries such as
  "PM7 - Diagnostics" / "PM8 - Commodity-specific ..." cannot match.
  The REFERENCES section is excluded from extraction: a bibliography line
  citing PM 7/xxx proves that the standard exists, not that it applies to
  this datasheet.
* Categorization lines (``EPPO Categorization:`` / ``EU Categorization:``)
  are the only non-sentence evidence and are stored verbatim with
  ``confidence = "official_status"``.
* Sentences longer than 400 characters are reduced to the keyword-bearing
  clause when possible; otherwise they are truncated at a word boundary and
  counted in ``stats.records_truncated_400``.  The action_text is never
  paraphrased.

Data source
-----------
    https://gd.eppo.int/taxon/{CODE}/datasheet    (server-rendered HTML)

Requests are throttled to >= 1.05 s, retried twice with exponential backoff
on 429/5xx, and cached per code under
``src/tools/control_detection/data/datasheet_cache/`` so a restart skips every page
that was already downloaded.  404s are recorded with a ``.404`` marker.

Usage
-----
    python src/tools/control_detection/harvest_eppo_datasheets.py
    python src/tools/control_detection/harvest_eppo_datasheets.py --offline
    python src/tools/control_detection/harvest_eppo_datasheets.py --delay 1.2 --max-seconds 600
"""

from __future__ import annotations

import argparse
import html as html_mod
import json
import os
import re
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent.parent.parent
INDEX_JSON = ROOT / "data" / "site" / "control_index.json"
OUT_JSON = ROOT / "data" / "site" / "control_eppo_datasheet.json"
COPY_JSON = ROOT / "src/tools/control_detection" / "data" / "control_eppo_datasheet.json"
AUDIT_TSV = ROOT / "src/tools/control_detection" / "data" / "control_eppo_datasheet_audit.tsv"
CACHE_DIR = ROOT / "src/tools/control_detection" / "data" / "datasheet_cache"

BASE = "https://gd.eppo.int"
UA = ("plant-virus-db-pipeline/1.0 (academic research; plant virus database "
      "assembly; contact: pipeline@example.org)")
SOURCE = "EPPO Global Database datasheets"

CATEGORIES = [
    "quarantine",
    "certification",
    "inspection",
    "diagnostic_protocol",
    "sampling",
    "visual_inspection",
    "pathway_risk_control",
]

# Sections that are cut off before extraction.
# REFERENCES: a bibliography line proves a standard exists, not that it
# applies here.  ACKNOWLEDGEMENTS: names institutions ("... Plant Quarantine
# Center"), which is not pest evidence.  DATASHEET HISTORY is page metadata.
CUT_SECTIONS = {"REFERENCES", "ACKNOWLEDGEMENTS", "DATASHEET HISTORY"}

# --------------------------------------------------------------------------
# text helpers
# --------------------------------------------------------------------------
H3_RE = re.compile(r"<h3[^>]*>(.*?)</h3>", re.S | re.I)
H4_RE = re.compile(r"<h4[^>]*>(.*?)</h4>", re.S | re.I)
TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")

# Sentence boundary: period/question/exclamation followed by whitespace and
# an upper-case letter, a digit, an opening parenthesis or a quote.
SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\u00C0-\u024F(\"\u201C])")
ABBREV_END_RE = re.compile(
    r"(?:\b(?:et al|e\.g|i\.e|spp|subsp|var|cf|no|fig|figs|tab|approx|ca|"
    r"vs|Dr|Mr|Mrs|Ms|Prof|St|eds?|vol|pp|max|min|pers|comm|unpubl|refs?|"
    r"rev)|\b[A-Z])\.$",
    re.I,
)
LIGATURE_MAP = {"\ufb01": "fi", "\ufb02": "fl"}


def fold(text: str) -> str:
    """Fold ligatures only (used for keyword matching, not for storage)."""
    for src, dst in LIGATURE_MAP.items():
        text = text.replace(src, dst)
    return text


def clean_fragment(raw: str) -> str:
    """Tags -> nothing, entities -> characters, whitespace collapsed.

    No paraphrase: the text is exactly what the page renders, minus markup.
    """
    txt = TAG_RE.sub("", raw)
    txt = html_mod.unescape(txt)
    txt = txt.replace("\xa0", " ").replace("\u2009", " ").replace("\u202f", " ")
    return WS_RE.sub(" ", txt).strip()


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# --------------------------------------------------------------------------
# polite fetcher with per-code breakpoint cache
# --------------------------------------------------------------------------
class DatasheetFetcher:
    def __init__(self, delay: float, offline: bool, deadline: float):
        self.delay = max(1.05, delay)
        self.offline = offline
        self.deadline = deadline
        self.last = 0.0
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en",
        })
        self.network_calls = 0
        self.cache_hits = 0
        self.failures: list[tuple[str, str]] = []

    # -- cache paths -------------------------------------------------------
    def cache_path(self, code: str) -> Path:
        return CACHE_DIR / f"{code}.html"

    def missing_path(self, code: str) -> Path:
        return CACHE_DIR / f"{code}.404"

    def error_path(self, code: str) -> Path:
        return CACHE_DIR / f"{code}.error"

    def _throttle(self) -> None:
        wait = self.delay - (time.time() - self.last)
        if wait > 0:
            time.sleep(wait)
        self.last = time.time()

    # -- fetch -------------------------------------------------------------
    def get(self, code: str):
        """Return (html, status, detail).

        status is one of: "cache", "ok", "not_found", "error", "offline".
        """
        cp = self.cache_path(code)
        if cp.exists() and cp.stat().st_size > 0:
            self.cache_hits += 1
            return cp.read_text(encoding="utf-8", errors="replace"), "cache", ""
        if self.missing_path(code).exists():
            self.cache_hits += 1
            return None, "not_found", "cached 404"
        ep = self.error_path(code)
        if ep.exists():
            self.cache_hits += 1
            return None, "error", ep.read_text(encoding="utf-8", errors="replace").strip()

        if self.offline:
            return None, "offline", "offline mode, no cached page"
        if time.time() > self.deadline:
            return None, "error", "time budget exhausted"

        url = f"{BASE}/taxon/{code}/datasheet"
        backoff = 3.0
        last_detail = ""
        for attempt in range(3):  # one try + two retries
            self._throttle()
            try:
                self.network_calls += 1
                resp = self.session.get(url, timeout=45, allow_redirects=True)
                if resp.status_code == 200:
                    # A real datasheet has the h1 title; a 200 placeholder
                    # page without it is treated as "not available".
                    atomic_write_bytes(cp, resp.content)
                    return resp.text, "ok", ""
                if resp.status_code == 404:
                    atomic_write_text(
                        self.missing_path(code),
                        f"HTTP 404 for {url} at "
                        f"{datetime.now(timezone.utc).isoformat(timespec='seconds')}\n",
                    )
                    return None, "not_found", "HTTP 404"
                if resp.status_code in (429, 500, 502, 503, 504):
                    last_detail = f"HTTP {resp.status_code}"
                    time.sleep(30.0 if resp.status_code == 429 else backoff)
                    backoff *= 2.5
                    continue
                # Any other status: remember and fail.
                last_detail = f"HTTP {resp.status_code}"
                break
            except requests.RequestException as exc:
                last_detail = type(exc).__name__
                time.sleep(backoff)
                backoff *= 2.5

        self.failures.append((code, last_detail or "unknown"))
        atomic_write_text(
            self.error_path(code),
            f"{last_detail or 'unknown'} for {url} at "
            f"{datetime.now(timezone.utc).isoformat(timespec='seconds')}\n",
        )
        return None, "error", last_detail or "unknown"


# --------------------------------------------------------------------------
# datasheet parser
# --------------------------------------------------------------------------
def extract_body(raw: str):
    """Datasheet body after the <h1> title, before the citation block."""
    if not raw:
        return None
    raw = re.sub(r"<!--.*?-->", " ", raw, flags=re.S)
    raw = re.sub(r"<(script|style)\b.*?</\1>", " ", raw, flags=re.S | re.I)
    m = re.search(r"<h1[^>]*>\s*EPPO\s+Datasheet", raw, re.I)
    if not m:
        # Some very old/minimal pages have the div but not the h1.
        m = re.search(r'<div\s+class="datasheet"', raw, re.I)
        if not m:
            return None
    body = raw[m.start():]
    cut = body.lower().find("how to cite this datasheet")
    if cut > 0:
        body = body[:cut]
    return body


def split_sections(body: str):
    """[(section_name, [ (subsection, block_text), ... ]), ...]"""
    parts = H3_RE.split(body)
    sections = []
    # parts = [pre, h3_title, content, h3_title, content, ...]
    for i in range(1, len(parts), 2):
        title_html = re.sub(r"<small\b.*?</small>", " ", parts[i],
                            flags=re.S | re.I)
        name = clean_fragment(title_html).upper()
        name = re.sub(r"\s+", " ", name).strip()
        content = parts[i + 1] if i + 1 < len(parts) else ""
        if not name:
            continue
        blocks = []
        sub_parts = H4_RE.split(content)
        # sub_parts = [pre, h4_title, content, h4_title, content, ...]
        lead = clean_blocks(sub_parts[0])
        for block in lead:
            blocks.append(("", block))
        for j in range(1, len(sub_parts), 2):
            sub_html = re.sub(r"<small\b.*?</small>", " ", sub_parts[j],
                              flags=re.S | re.I)
            sub = clean_fragment(sub_html).strip()
            sub = re.sub(r"\s+", " ", sub)
            for block in clean_blocks(sub_parts[j + 1] if j + 1 < len(sub_parts) else ""):
                blocks.append((sub, block))
        sections.append((name, blocks))
    return sections


BLOCK_SPLIT_RE = re.compile(r"</p\s*>|<br\s*/?>|</li\s*>|<p\b[^>]*>|<li\b[^>]*>", re.I)


def clean_blocks(html_frag: str) -> list[str]:
    if not html_frag:
        return []
    frag = BLOCK_SPLIT_RE.sub("\n@@\n", html_frag)
    frag = re.sub(r"</?div\b[^>]*>", "\n@@\n", frag, flags=re.I)
    out = []
    for piece in frag.split("@@"):
        txt = clean_fragment(piece)
        if len(txt) < 4:
            continue
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", txt):
            continue
        if re.fullmatch(r"[\d\s.,;:()/-]+", txt):
            continue
        low = txt.lower()
        if low.startswith("view more ") or low.startswith("how to cite"):
            continue
        if low.startswith("epo code") or low.startswith("eppo code:"):
            # "EPPO Code: TSWV00" is an identifier, not evidence.
            if re.fullmatch(r"eppo code:\s*[a-z0-9]+", low):
                continue
        out.append(txt)
    return out


def split_sentences(text: str) -> list[str]:
    text = WS_RE.sub(" ", text).strip()
    if not text:
        return []
    raw_parts = SENT_SPLIT_RE.split(text)
    out: list[str] = []
    for part in raw_parts:
        part = part.strip()
        if not part:
            continue
        if out and (ABBREV_END_RE.search(out[-1]) or part[:1].islower()):
            out[-1] = f"{out[-1]} {part}"
        else:
            out.append(part)
    return out


# --------------------------------------------------------------------------
# classification
# --------------------------------------------------------------------------
CAT_LINE_RE = re.compile(r"^(EPPO|EU)\s+Categorization:\s*(.+)$", re.I)

QUARANTINE_NEG_RE = re.compile(
    # "not considered/listed/regarded/... as a quarantine pest"
    r"\b(?:not|never|cannot|can\s+not|no\s+longer|neither|none)\b"
    r"[^.;]{0,80}\b(?:consider|list|regard|class|recogni[sz]|qualif|"
    r"justif|name|treat|declare)\w*\b[^.;]{0,40}\bquarantine\b"
    # "does not list it as a quarantine pest", "is not of quarantine significance"
    r"|\b(?:not|never|no|none|neither|cannot|can\s+not|without)\b"
    r"[^.;]{0,60}\bquarantine\s+(?:pest|status|significance|importance|organism)\b"
    # "quarantine status cannot be justified", "... quarantine pest, this was not done"
    r"|\bquarantine\s+(?:pest|status|significance|importance|organism)\b"
    r"[^.;]{0,120}\b(?:cannot|can\s+not|(?:is|are|was|were|has|have|does|do)\s+not|"
    r"no\s+longer)\b"
    # explicit non-quarantine language
    r"|\bnon[- ]quarantine\b|\bderegulat\w*\b|\bnone\s+at\s+all\b",
    re.I,
)

# A sentence-level quarantine record needs a *positive* statement, not just
# the word "quarantine" (which also occurs in institution names such as
# "All-Russian Plant Quarantine Center" and in titles such as "Pest-free
# areas ... for quarantine pests of potato").
QUARANTINE_POSITIVE = [
    (re.compile(r"\bpost[- ]entry\s+quarantine\b", re.I),
     "Post-entry quarantine programme"),
    (re.compile(r"\bquarantine\s+(?:programmes?|programs?|measures?|"
                r"restrictions?|rules?|requirements?|procedures?|testing|"
                r"surveillance)\b", re.I),
     "Quarantine measure"),
    (re.compile(r"\b(?:A1|A2)\s+(?:quarantine\s+)?(?:list|pest)\b", re.I),
     "EPPO A1/A2 quarantine list"),
    (re.compile(r"\b(?:EPPO|EU)\s+A[12]\b", re.I),
     "EPPO A1/A2 quarantine list"),
    (re.compile(r"\b(?:is|are|was|were|included|added|listed|consider\w*|"
                r"regard\w*|class\w*|qualif\w*|met\s+the\s+criteria|list\w*)\b"
                r"[^.;]{0,80}\bquarantine\s+(?:pest|organism)\b", re.I),
     "Quarantine pest status"),
    (re.compile(r"\b(?:of\s+)?quarantine\s+(?:significance|importance|status)\b",
                re.I),
     "Quarantine status / significance"),
    (re.compile(r"\b(?:held\s+in|released\s+from)\s+quarantine\b", re.I),
     "Quarantine procedure"),
]

CERT_RE = re.compile(
    r"certification\s+schemes?|"
    r"\bcertified\s+(?:material|planting|seed|stock|plants?|propagules?)|"
    r"healthy\s+planting\s+material|"
    r"PM\s?4/\s?\d+",
    re.I,
)
PM4_RE = re.compile(r"PM\s?4/\s?(\d+)", re.I)
# Optional title right after the PM 4/number, e.g. "PM 4/28 Certification
# scheme for seed potatoes".
PM_TITLE_RE = re.compile(
    r"^[A-Z][A-Za-z0-9 ,/()'\-]{2,70}?"
    r"(?=\s*\(|\s*\.\s|\s*\)|\s+EPPO\b|$)"
)

INSPECT_RE = re.compile(
    r"\binspect(?:ion|ions|ed|ing|s)?\b|"
    r"\bmonitored\s+with\b|"
    r"\btesting\s+during\b",
    re.I,
)
VISUAL_RE = re.compile(
    r"visual(?:ly)?\s+(?:inspect|examin)\w*|"
    r"visual\s+(?:inspection|examination)s?",
    re.I,
)
SYMPTOM_RE = re.compile(r"\bsymptom(?:s|atic)?\b", re.I)
EXAM_VERB_RE = re.compile(
    r"\binspect\w*\b|\bexamin\w*\b|\bmonitor\w*\b|\bsurvey\w*\b|"
    r"\bscout\w*\b",
    re.I,
)
SYMPTOM_BASED_RE = re.compile(r"\bbased\s+on\s+symptoms?\b", re.I)

PM7_RE = re.compile(r"PM\s?7\s*/\s*\d+(?:\s*\(\s*\d+\s*\))?", re.I)
SAMPLING_RE = re.compile(r"\bsampl(?:e|es|ed|ing)\b", re.I)

PATHWAY_RES = [
    (re.compile(r"\bregulated\s+non[- ]quarantine\b|\bnon[- ]quarantine\s+pest\b|"
                r"\bRNQP\b", re.I),
     "Regulated non-quarantine pest (RNQP)"),
    (re.compile(r"\bpest[- ]free\b", re.I), "Pest-free area / place of production"),
    (re.compile(r"\bimport\s+requirements?\b", re.I), "Import requirements"),
    (re.compile(r"\bpathway\b", re.I), "Pathway (plants for planting)"),
]


def pm7_label(sentence: str) -> str:
    m = PM7_RE.search(sentence)
    if not m:
        return "EPPO diagnostic protocol"
    number = re.sub(r"\s+", " ", m.group(0))
    number = re.sub(r"PM\s?7\s*/\s*", "PM 7/", number, flags=re.I)
    number = re.sub(r"\(\s*(\d+)\s*\)", r"(\1)", number)
    tail = sentence[m.end(): m.end() + 90].strip()
    tail = re.sub(r"^[)\],.;:]+", "", tail).strip()
    if tail and not tail.startswith("(") and not re.match(r"^(?:EPPO|eppo)\b", tail):
        title = PM_TITLE_RE.match(tail)
        if title:
            label = f"{number} {title.group(0).strip(' ,;:')}"
            if len(label) <= 90:
                return label
    return number


def fit_400(sentence: str, patterns: list[re.Pattern]) -> tuple[str, bool]:
    """Return (action_text <= 400 chars, truncated_flag).

    The datasheet has a few 500-900 character sentences.  When that happens
    the shortest meaningful window around the keyword is kept, cut at a
    clause or word boundary, and marked with a leading/trailing ellipsis.
    The text itself is never rewritten.
    """
    if len(sentence) <= 400:
        return sentence, False

    positions = [m.start() for p in patterns for m in p.finditer(sentence)]
    pos = min(positions) if positions else 0

    def window(start: int) -> str:
        prefix = "" if start == 0 else "\u2026 "
        max_body = 400 - len(prefix)
        if start + max_body >= len(sentence):
            body = sentence[start:]
            suffix = ""
        else:
            budget = max_body - 2      # room for the trailing " …"
            chunk = sentence[start:start + budget]
            cut = chunk.rfind(" ")
            if cut < budget - 150:
                cut = budget - 1
            body = chunk[:cut].rstrip(" ,;:")
            suffix = " \u2026"
        return (prefix + body + suffix).strip()[:400]

    start = 0
    if pos > 240:
        start = max(0, pos - 200)
        m = re.search(r"(?:[;:]|\.)\s+", sentence[start:pos])
        if m:
            start += m.end()
    text = window(start)
    if not any(p.search(text) for p in patterns):
        text = window(max(0, pos - 60))
    return text, True


def sampling_ok(sentence: str) -> bool:
    """Sampling needs an action/context, not just the word 'sample'."""
    if re.search(r"\bsampling\b", sentence, re.I):
        return True
    for m in re.finditer(r"\bsampl(?:e|es)\b", sentence, re.I):
        ctx = sentence[max(0, m.start() - 70): m.end() + 70]
        if re.search(r"\b(?:tak(?:e|en|ing)|collect\w*|composit\w*|random\w*|"
                     r"pooled?|test\w*|assay\w*|analys\w*)\b", ctx, re.I):
            return True
    return False


def visual_ok(sentence: str) -> bool:
    """'visual inspection' or symptom + inspection verb in the same window."""
    if VISUAL_RE.search(sentence) or SYMPTOM_BASED_RE.search(sentence):
        return True
    for m in SYMPTOM_RE.finditer(sentence):
        ctx = sentence[max(0, m.start() - 90): m.end() + 90]
        if EXAM_VERB_RE.search(ctx):
            return True
    return False


def classify_sentence(sentence: str) -> list[tuple[str, str, list[re.Pattern]]]:
    """Return [(category, label, patterns_that_matched)] for one sentence."""
    matches: list[tuple[str, str, list[re.Pattern]]] = []
    s = fold(sentence)
    low = s.lower()

    # ---- quarantine (sentence level; categorization handled separately) --
    # A positive pattern is required; the mere word "quarantine" is not
    # enough (institution names / standard titles mention it in passing).
    if not QUARANTINE_NEG_RE.search(s):
        for pat, pos_label in QUARANTINE_POSITIVE:
            if pat.search(s):
                if re.search(r"post[- ]entry\s+quarantine", s, re.I):
                    label = "Post-entry quarantine programme"
                elif re.search(r"\bA1\b", s, re.I) and re.search(r"\bA2\b", s, re.I):
                    label = "EPPO A1/A2 quarantine list"
                elif re.search(r"\bA1\b", s, re.I) and re.search(
                        r"\b(?:list|pest)\b", s, re.I):
                    label = "EPPO A1 quarantine list"
                elif re.search(r"\bA2\b", s, re.I) and re.search(
                        r"\b(?:list|pest)\b", s, re.I):
                    label = "EPPO A2 quarantine list"
                else:
                    label = pos_label
                matches.append(("quarantine", label, [pat]))
                break

    # ---- certification ----------------------------------------------------
    cert_exemplar_only = re.search(
        r"\b(?:e\.g\.|such as|as in|as performed in)\b[^.]{0,60}"
        r"certification\s+schemes?",
        s, re.I)
    if CERT_RE.search(s) and not cert_exemplar_only:
        m = PM4_RE.search(s)
        if m:
            num = m.group(1)
            label = f"PM 4/{num} certification scheme"
            tail = s[m.end(): m.end() + 90].strip()
            t = PM_TITLE_RE.match(tail) if tail else None
            if t:
                title = t.group(0).strip(" ,;:")
                if re.match(r"certification\s+schemes?\b", title, re.I):
                    candidate = f"PM 4/{num} {title}"
                else:
                    candidate = f"PM 4/{num} certification scheme ({title})"
                if len(candidate) <= 100:
                    label = candidate
        elif re.search(r"healthy\s+planting\s+material", s, re.I):
            label = "Healthy planting material"
        elif re.search(r"certified\s+", s, re.I):
            label = "Certified planting material"
        else:
            label = "EPPO certification scheme"
        matches.append(("certification", label,
                        [CERT_RE, PM4_RE]))

    # ---- inspection -------------------------------------------------------
    if INSPECT_RE.search(s):
        if VISUAL_RE.search(s):
            label = "Visual inspection"
        elif re.search(r"monitored\s+with", s, re.I):
            label = "Monitoring with traps"
        elif re.search(r"testing\s+during", s, re.I):
            label = "Testing during propagation"
        else:
            label = "Inspection"
        matches.append(("inspection", label,
                        [INSPECT_RE, VISUAL_RE]))

    # ---- diagnostic protocol ---------------------------------------------
    if PM7_RE.search(s):
        matches.append(("diagnostic_protocol", pm7_label(s),
                        [PM7_RE]))

    # ---- sampling ---------------------------------------------------------
    if sampling_ok(s):
        matches.append(("sampling", "Sampling", [SAMPLING_RE]))

    # ---- visual inspection ------------------------------------------------
    if visual_ok(s):
        label = ("Visual inspection"
                 if VISUAL_RE.search(s) else "Symptom-based inspection")
        matches.append(("visual_inspection", label,
                        [VISUAL_RE, SYMPTOM_RE, EXAM_VERB_RE, SYMPTOM_BASED_RE]))

    # ---- pathway risk control --------------------------------------------
    pathway_negated = bool(
        re.search(r"\b(?:is|are|was|were|be|been)\s+not\s+(?:considered\s+)?"
                  r"(?:a\s+|an\s+)?(?:highly\s+)?(?:unlikely\s+)?pathway\b", s, re.I)
        or re.search(r"\b(?:not|no|never)\b[^.;]{0,50}\bpathway\b", s, re.I)
        or re.search(r"\bpathway\b[^.;]{0,50}\b(?:not|no|unlikely)\b", s, re.I)
        or re.search(r"\bnot\s+(?:a\s+)?pest[- ]free\b", s, re.I)
    )
    if not pathway_negated:
        for pat, label in PATHWAY_RES:
            if pat.search(s):
                matches.append(("pathway_risk_control", label, [pat]))
                break

    return matches


def categorize_line(block: str):
    """Handle 'EPPO Categorization: A2 list' / 'EU Categorization: RNQP ...'."""
    m = CAT_LINE_RE.match(block)
    if not m:
        return []
    source = m.group(1).upper()
    value = m.group(2).strip()
    out = []
    # One EU line can carry several statuses:
    #   "Quarantine pest (...), PZ Quarantine pest (...), RNQP (...)"
    pieces = re.split(
        r",\s+(?=(?:RNQP|A1|A2|Alert|Emergency|Quarantine|PZ\b|EU\b))",
        value)
    for piece in pieces:
        piece = piece.strip()
        if not piece:
            continue
        if re.search(r"\bA1\b|\bA2\b|\balert\b|quarantine\s+pest", piece, re.I):
            out.append(("quarantine", f"{source} {piece}", "official_status"))
        if re.search(r"\bRNQP\b|regulated\s+non[- ]quarantine", piece, re.I):
            out.append(("pathway_risk_control", f"EU {piece}", "official_status"))
    return out


# --------------------------------------------------------------------------
# per-datasheet extraction
# --------------------------------------------------------------------------
def harvest_one(code: str, virus: str, raw: str):
    """Return (records, sentence_count, found_flag, truncated_count)."""
    body = extract_body(raw)
    if body is None:
        return [], 0, False
    sections = split_sections(body)
    if not sections:
        return [], 0, False

    url = f"{BASE}/taxon/{code}/datasheet"
    records: list[dict] = []
    seen: set[tuple[str, str]] = set()
    sentence_count = 0
    truncated = 0

    def emit(category: str, label: str, action: str, section: str,
             confidence: str, key: str, patterns: list[re.Pattern]) -> None:
        nonlocal truncated
        action = action.strip()
        if not action:
            return
        dedupe = (category, key)
        if dedupe in seen:
            return
        seen.add(dedupe)
        text, was_trunc = fit_400(action, patterns)
        # fit_400 already trims; count only real truncation
        if was_trunc:
            truncated += 1
        records.append({
            "virus": virus,
            "eppo_code": code,
            "method_category": category,
            "method_label": label,
            "action_text": text,
            "quote_section": section,
            "url": url,
            "confidence": confidence,
            "evidence_class": "datasheet_quote",
        })

    for section, blocks in sections:
        if section in CUT_SECTIONS:
            continue
        for subsection, block in blocks:
            quote_section = f"{section} > {subsection}" if subsection else section

            # 1) categorization lines (official status, not a sentence)
            cat_hit = CAT_LINE_RE.match(block) is not None
            for category, label, confidence in categorize_line(block):
                emit(category, label, block, quote_section, confidence,
                     key=f"{block.lower()}|{label.lower()}", patterns=[])
            if cat_hit:
                # The line is a status field, already recorded above; do not
                # also treat it as a sentence (that would double count).
                continue

            # 2) sentence-level evidence
            for sentence in split_sentences(block):
                sentence_count += 1
                for category, label, patterns in classify_sentence(sentence):
                    emit(category, label, sentence, quote_section,
                         "sentence_quote", key=sentence.lower(),
                         patterns=patterns)

    # Keep only the seven target categories (defensive; classify only emits those).
    records = [r for r in records if r["method_category"] in CATEGORIES]
    records.sort(key=lambda r: (CATEGORIES.index(r["method_category"]),
                                r["action_text"].lower()))
    return records, sentence_count, True, truncated


# --------------------------------------------------------------------------
# build
# --------------------------------------------------------------------------
def load_taxa() -> list[dict]:
    data = json.loads(INDEX_JSON.read_text(encoding="utf-8"))
    taxa = []
    for row in data.get("taxa") or []:
        code = (row.get("eppo_code") or "").strip().upper()
        if not code:
            continue
        taxa.append({
            "eppo_code": code,
            "virus": (row.get("virus") or row.get("virus_common") or "").strip(),
        })
    # stable, unique
    seen = set()
    unique = []
    for t in taxa:
        if t["eppo_code"] in seen:
            continue
        seen.add(t["eppo_code"])
        unique.append(t)
    return unique


def build_audit_tsv(records: list[dict], limit: int = 200) -> str:
    header = ["eppo_code", "virus", "method_category", "method_label",
              "confidence", "quote_section", "action_text", "url"]
    lines = ["\t".join(header)]
    for rec in records[:limit]:
        row = [
            rec["eppo_code"], rec["virus"], rec["method_category"],
            rec["method_label"], rec["confidence"], rec["quote_section"],
            rec["action_text"].replace("\t", " ").replace("\n", " "),
            rec["url"],
        ]
        lines.append("\t".join(row))
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Harvest EPPO datasheets and extract sentence-level "
                    "evidence for seven control categories")
    ap.add_argument("--delay", type=float, default=1.05,
                    help="seconds between HTTP requests (min 1.05)")
    ap.add_argument("--offline", action="store_true",
                    help="no network; use the per-code cache only")
    ap.add_argument("--max-seconds", type=float, default=900.0,
                    help="network time budget for the whole run")
    ap.add_argument("--limit", type=int, default=0,
                    help="process only the first N codes (debug)")
    args = ap.parse_args(argv)

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

    started = time.time()
    taxa = load_taxa()
    if args.limit:
        taxa = taxa[: args.limit]
    print(f"[1/4] taxa loaded: {len(taxa)} codes")

    fetcher = DatasheetFetcher(args.delay, args.offline,
                               started + args.max_seconds)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)

    records: list[dict] = []
    not_available: list[dict] = []
    found_codes: list[str] = []
    sentences_scanned = 0
    truncated_total = 0
    processed = 0

    print(f"[2/4] fetching datasheets (delay {fetcher.delay:.2f}s, "
          f"cache {CACHE_DIR})")
    for i, tax in enumerate(taxa, 1):
        code, virus = tax["eppo_code"], tax["virus"]
        raw, status, detail = fetcher.get(code)
        processed += 1
        if raw is None:
            not_available.append({
                "eppo_code": code,
                "virus": virus,
                "reason": detail or status,
            })
        else:
            if extract_body(raw) is None:
                not_available.append({
                    "eppo_code": code,
                    "virus": virus,
                    "reason": "HTTP 200 but no EPPO Datasheet body",
                })
            else:
                recs, n_sent, found, trunc = harvest_one(code, virus, raw)
                found_codes.append(code)
                records.extend(recs)
                sentences_scanned += n_sent
                truncated_total += trunc
        if i % 10 == 0 or i == len(taxa):
            print(f"      {i}/{len(taxa)} codes | datasheets {len(found_codes)} | "
                  f"records {len(records)} | not_available {len(not_available)}")

    # stable ordering
    records.sort(key=lambda r: (r["eppo_code"],
                                CATEGORIES.index(r["method_category"]),
                                r["action_text"].lower()))

    by_category = {cat: 0 for cat in CATEGORIES}
    for rec in records:
        by_category[rec["method_category"]] += 1
    viruses_covered = len({r["eppo_code"] for r in records})

    generated = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    stats = {
        "codes_registered": len(taxa),
        "codes_fetched": processed,
        "datasheets_found": len(found_codes),
        "not_available": len(not_available),
        "not_available_codes": [
            {"eppo_code": n["eppo_code"], "virus": n["virus"], "reason": n["reason"]}
            for n in not_available
        ],
        "records": len(records),
        "by_category": by_category,
        "viruses_covered": viruses_covered,
        "sentences_scanned": sentences_scanned,
        "records_truncated_400": truncated_total,
        "network_requests": fetcher.network_calls,
        "cache_hits": fetcher.cache_hits,
        "fetch_failures": [
            {"eppo_code": c, "reason": d} for c, d in fetcher.failures
        ],
    }

    payload = {
        "generated": generated,
        "source": SOURCE,
        "source_url_template": f"{BASE}/taxon/{{eppo_code}}/datasheet",
        "stats": stats,
        "not_available": not_available,
        "records": records,
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    atomic_write_text(OUT_JSON, text)
    atomic_write_text(COPY_JSON, text)
    atomic_write_text(AUDIT_TSV, build_audit_tsv(records, 200))

    print("[3/4] written:")
    print(f"      {OUT_JSON}")
    print(f"      {COPY_JSON}")
    print(f"      {AUDIT_TSV}")
    print("[4/4] stats")
    print(f"      datasheets_found={len(found_codes)} "
          f"not_available={len(not_available)} records={len(records)}")
    for cat in CATEGORIES:
        print(f"      {cat:<24} {by_category[cat]:>5}")
    print(f"      viruses_covered={viruses_covered} "
          f"sentences_scanned={sentences_scanned} "
          f"truncated={truncated_total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
