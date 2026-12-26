# -*- coding: utf-8 -*-
"""Deterministic claim extraction and citation-support scoring.

The module deliberately avoids any LLM dependence.  It splits a final agent
answer into checkable claim sentences, resolves ``[n]`` citation markers
against the turn's citation rows, and scores each claim against the cited
source text plus the tool results observed in the same turn.

Optional NLI rescoring is strictly best-effort: a caller-supplied ``nli_fn``
or the ``PVDB_CLAIM_NLI_URL`` HTTP endpoint may provide an entailment score,
but failures never raise and always fall back to the deterministic rule score.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Patterns
# ---------------------------------------------------------------------------

MARKER_RE = re.compile(r"\[(\d{1,3})\]")
CODE_FENCE_RE = re.compile(r"```.*?```", re.S)
CODE_FENCE_TILDE_RE = re.compile(r"~~~.*?~~~", re.S)
INLINE_CODE_RE = re.compile(r"`[^`\n]*`")

# Numeric/identifier patterns.  The accession/DOI/PMID patterns mirror
# verification.py so the two layers agree on what an identifier is.
ACCESSION_RE = re.compile(r"\b[A-Z]{1,4}_?\d{5,}(?:\.\d{1,2})?\b")
DOI_RE = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+\b", re.IGNORECASE)
PMID_RE = re.compile(r"\bPMID\s*[:：]?\s*(\d{1,9})\b", re.IGNORECASE)
NUMBER_RE = re.compile(r"(?<![A-Za-z0-9-])\d[\d,]*(?:\.\d+)?")
WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9'-]*")
CJK_RE = re.compile(r"[\u4e00-\u9fff]+")

# Markdown table lines / separators.
TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$")
HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s*")
BULLET_RE = re.compile(r"^\s*(?:[-*+•>]\s+|\d{1,2}[.)]\s+)")
BOLD_HEADING_RE = re.compile(r"^\s*\*\*[^*]+\*\*\s*[:：]?\s*$")

# Split on sentence punctuation, but not on protected decimal/abbreviation
# periods.  ``；`` and ``;`` both terminate a claim sentence.
SENTENCE_SPLIT_RE = re.compile(
    r"(?<=[。！？；!?;])|(?<=\.)(?=\s|$|[\"'”’)\]}])|[\r\n]+"
)

ABBREV_RE = re.compile(
    r"\b(?:e\.g|i\.e|et\s+al|etc|vs|cf|ca|approx|fig|figs|no|nos|dr|sp|spp|"
    r"ed|eds|vol|vols|pp|p|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\.",
    re.IGNORECASE,
)

STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "if", "then", "than", "so",
    "is", "are", "was", "were", "be", "been", "being", "has", "have",
    "had", "do", "does", "did", "of", "in", "on", "at", "to", "for",
    "from", "by", "with", "as", "into", "about", "over", "under", "that",
    "this", "these", "those", "it", "its", "their", "our", "your", "his",
    "her", "they", "them", "we", "you", "i", "he", "she", "which", "who",
    "whom", "whose", "what", "when", "where", "why", "how", "not", "no",
    "also", "very", "can", "could", "should", "would", "may", "might",
    "must", "will", "shall", "there", "here", "such", "both", "each",
    "either", "neither", "other", "another", "some", "any", "all", "more",
    "most", "less", "least", "only", "just", "however", "therefore", "thus",
    "while", "whereas", "using", "used", "use", "based", "found", "recorded",
    "reported", "shows", "show", "including", "includes", "include",
}

# Sentences that are pure limitation/scope/meta boilerplate.  These are kept
# deliberately narrower in split_claims than in evaluate_claims: split_claims
# drops literal limitation headings/disclaimers, while evaluate_claims still
# classifies any remaining uncited hedge sentence as low-risk not_checkable.
SPLIT_LIMITATION_RE = re.compile(
    r"(?i)^\s*(?:limitations?|caveats?|disclaimer|scope)\s*[:：]|"
    r"^\s*(?:局限|注意|说明|备注|声明)\s*[:：]|"
    r"\b(?:for\s+reference\s+only|not\s+(?:medical|clinical)\s+advice|"
    r"should\s+not\s+be\s+(?:used|considered))\b|"
    r"仅供参考|仅供.{0,8}参考|不构成.{0,8}(?:建议|结论)|"
    r"以上.{0,12}(?:仅供参考|不构成)"
)

META_LIMITATION_RE = re.compile(
    r"(?i)\blimitations?\b|\bcaveats?\b|\bdisclaimer\b|\bnot\s+found\b|"
    r"\bas\s+recorded\b|\breported\s+as\b|\bfields?\s+(?:are|is|were)\b|"
    r"\bcounts?\s+(?:are|is|were)\b|\bnot\s+merged\b|\btable\s+(?:shows|lists)\b|"
    r"\bcannot\b|\bcan't\b|\bunable\s+to\b|\bnot\s+available\b|"
    r"\bno\s+(?:data|records?|evidence)\b|\bfor\s+reference\s+only\b|"
    r"\bnot\s+(?:medical|clinical)\s+advice\b|"
    r"仅供|仅供参考|局限|注意|以上|未找到|未收录|无法|不能|不构成|可能存在"
)

FACT_VERB_RE = re.compile(
    r"(?i)\b(?:is|are|was|were|has|have|had|contains?|includes?|comprises?|"
    r"consists?|belongs?|infects?|causes?|transmitted|reported|shows?|found|"
    r"encodes?|ranges?|represents?|indicates?|suggests?|demonstrates?|"
    r"associated|occurs?|recorded|listed)\b|"
    r"是|为|有|包含|属于|报道|发现|显示|传播|感染|引起|共计|共|约|存在"
)

QUESTION_START_RE = re.compile(
    r"(?i)^\s*(?:what|which|who|when|where|why|how|is|are|was|were|"
    r"do|does|did|can|could|should|would|will)\b|^\s*(?:请问|是否|什么|哪些|哪个|怎么|如何)"
)

SOURCE_TEXT_KEYS = (
    "snippet", "excerpt", "abstract", "Abstract", "text", "content", "chunk",
    "definition", "title", "Title", "venue", "journal", "section", "source",
    "authors", "year", "url", "doi", "DOI", "pmid", "PMID",
)
CITED_SOURCE_KEYS = ("n", "title", "doi", "pmid", "source", "section", "url")

MAX_CLAIMS = 30


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _string(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return "; ".join(str(v) for v in value if v not in (None, ""))
    return re.sub(r"\s+", " ", str(value)).strip()


def _clean_doi(value: Any) -> str:
    raw = str(value or "").strip()
    raw = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", raw, flags=re.I)
    raw = re.sub(r"^doi:\s*", "", raw, flags=re.I)
    return raw.rstrip(".,;").strip()


def _clean_pmid(value: Any) -> str:
    raw = str(value or "").strip()
    raw = re.sub(r"^https?://pubmed\.ncbi\.nlm\.nih\.gov/", "", raw, flags=re.I)
    m = re.search(r"(\d{1,10})", raw)
    return m.group(1) if m else ""


def _strip_code(text: str) -> str:
    value = CODE_FENCE_RE.sub(" ", str(text or ""))
    value = CODE_FENCE_TILDE_RE.sub(" ", value)
    value = INLINE_CODE_RE.sub(" ", value)
    return value


def _strip_markdown_inline(text: str) -> str:
    value = str(text or "")
    # Markdown links [label](url) -> label (citation markers have no "(url)").
    value = re.sub(r"\[([^\]\n]+)\]\((?:[^)\n]+)\)", r"\1", value)

    def _inline_code(match: "re.Match[str]") -> str:
        content = match.group(1)
        # ``recs[1]`` is Python subscript syntax, not a citation marker: keep
        # the code text but neutralize bracket-number markers so downstream
        # claim citation extraction cannot confuse the two.
        return re.sub(r"\[(\d{1,3})\]", r"(\1)", content)

    value = re.sub(r"`([^`\n]*)`", _inline_code, value)
    value = value.replace("**", "").replace("__", "")
    value = value.replace("`", "")
    value = re.sub(r"<[^>\n]{1,200}>", " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value


def _is_limitation_only_for_split(sentence: str) -> bool:
    return bool(SPLIT_LIMITATION_RE.search(str(sentence or "").strip()))


def _is_meta_or_limitation(sentence: str) -> bool:
    return bool(META_LIMITATION_RE.search(str(sentence or "")))


# ---------------------------------------------------------------------------
# Sentence splitting
# ---------------------------------------------------------------------------

def _split_sentence_line(line: str) -> List[str]:
    """Split one markdown-cleaned line into sentences without breaking
    decimals, accessions, DOIs or common abbreviations."""
    if not line:
        return []
    placeholders: List[str] = []

    def _protect(match: "re.Match[str]") -> str:
        placeholders.append(match.group(0))
        return "\x00P%d\x00" % (len(placeholders) - 1)

    text = line
    # Protect whole DOIs first (they can contain letters + dots).
    text = DOI_RE.sub(_protect, text)
    # Protect common abbreviations (e.g., "et al.", "e.g.").
    text = ABBREV_RE.sub(_protect, text)
    # Protect decimal dots anywhere (also version numbers like NC_013413.1).
    text = re.sub(r"(?<=\d)\.(?=\d)", lambda m: _protect(m), text)

    parts = SENTENCE_SPLIT_RE.split(text)
    out: List[str] = []
    for part in parts:
        for idx, original in enumerate(placeholders):
            part = part.replace("\x00P%d\x00" % idx, original)
        part = part.strip()
        if part:
            out.append(part)
    return out


def _clean_claim_text(text: str) -> str:
    value = _strip_markdown_inline(text)
    # Strip residual list/blockquote punctuation.
    value = re.sub(r"^[\s>*•·-]+", "", value)
    # Remove a leading numbered list marker such as "1. " / "1) ".
    value = re.sub(r"^\d{1,2}[.)]\s+", "", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value


def _is_table_row(raw: str) -> bool:
    s = raw.strip()
    if not s:
        return False
    if TABLE_SEP_RE.match(s):
        return True
    if s.startswith("|"):
        return True
    if s.count("|") >= 2 and re.match(r"^[^|]{1,80}\|", s):
        return True
    return False


def _is_pure_heading(raw: str) -> bool:
    s = raw.strip()
    if not s:
        return False
    if HEADING_RE.match(s):
        return True
    if BOLD_HEADING_RE.match(s):
        inner = _strip_markdown_inline(s)
        # A fully bold *factual* sentence is still a claim; only short title
        # labels without terminal punctuation/digits/markers are headings.
        if (len(inner) < 80
                and not re.search(r"[.!?。！？]\s*$", inner)
                and not MARKER_RE.search(inner)
                and not re.search(r"\d", inner)):
            return True
    if re.fullmatch(r"[-=*_]{3,}", s):
        return True
    return False


def split_claims(answer: str) -> List[str]:
    """Split a final answer into trimmed, unique claim sentences (max 30).

    Fenced code blocks, markdown table rows/separators, pure headings,
    questions, pure limitation boilerplate and very short fragments (<15
    characters) are skipped.  Markdown emphasis/backticks are stripped while
    ``[n]`` citation markers are preserved.
    """
    raw_text = str(answer or "")
    if not raw_text.strip():
        return []
    raw_text = CODE_FENCE_RE.sub("\n", raw_text)
    raw_text = CODE_FENCE_TILDE_RE.sub("\n", raw_text)

    claims: List[str] = []
    seen = set()

    for raw_line in re.split(r"\r?\n", raw_text):
        line_stripped = raw_line.strip()
        if not line_stripped:
            continue
        if _is_pure_heading(raw_line) or _is_table_row(raw_line):
            continue
        # Remove bullet/blockquote marker from the raw line before sentence
        # splitting (a heading with a bullet was handled above).
        line = BULLET_RE.sub("", line_stripped)
        if not line.strip():
            continue
        line = _strip_markdown_inline(line)
        if _is_pure_heading(line):
            continue
        for sentence in _split_sentence_line(line):
            # Inline markdown can remain between punctuation; clean again.
            cleaned = _clean_claim_text(sentence)
            if not cleaned:
                continue
            if len(cleaned) < 15:
                continue
            if TABLE_SEP_RE.match(cleaned) or cleaned.startswith("|"):
                continue
            if cleaned.startswith("#"):
                continue
            if cleaned.endswith(("?", "？", "吗")):
                continue
            if QUESTION_START_RE.match(cleaned) and cleaned.endswith(("?", "？")):
                continue
            if cleaned.endswith((":", "：")) and len(cleaned) < 80:
                # Section lead-ins ("Results:", "Key findings:") are headings.
                continue
            if _is_limitation_only_for_split(cleaned):
                continue
            if cleaned in seen:
                continue
            seen.add(cleaned)
            claims.append(cleaned)
            if len(claims) >= MAX_CLAIMS:
                return claims
    return claims


def extract_claim_citations(claim: str) -> List[int]:
    """Return unique ``[n]`` marker numbers outside code spans, in order."""
    text = _strip_code(claim)
    out: List[int] = []
    seen = set()
    for match in MARKER_RE.finditer(text):
        try:
            n = int(match.group(1))
        except (TypeError, ValueError):
            continue
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


# ---------------------------------------------------------------------------
# Evidence / citation collection
# ---------------------------------------------------------------------------

def _collect_citations(
    citations: Optional[List[Dict[str, Any]]],
    observed: Optional[List[Dict[str, Any]]],
) -> "tuple":
    """Collect citation rows from argument + observed payloads, dedupe by n."""
    ordered: List[Dict[str, Any]] = []
    by_n: Dict[int, Dict[str, Any]] = {}

    def _add(row: Any, fallback_n: Optional[int] = None) -> None:
        if not isinstance(row, dict):
            return
        raw_n = row.get("n", fallback_n)
        try:
            n = int(raw_n)
        except (TypeError, ValueError):
            n = fallback_n
        if n is None or n < 1:
            return
        if n in by_n:
            target = by_n[n]
            for key, value in row.items():
                if key == "n":
                    continue
                if value not in (None, "") and target.get(key) in (None, ""):
                    target[key] = value
            return
        item = dict(row)
        item["n"] = n
        by_n[n] = item
        ordered.append(item)

    for idx, row in enumerate(citations or []):
        _add(row, fallback_n=idx + 1)

    for obs in observed or []:
        if not isinstance(obs, dict) or obs.get("is_error"):
            continue
        payload = obs.get("payload")
        if not isinstance(payload, dict):
            continue
        rows = payload.get("citations")
        if isinstance(rows, list):
            for idx, row in enumerate(rows):
                _add(row, fallback_n=idx + 1)
        data = payload.get("data")
        if isinstance(data, dict):
            rows = data.get("citations")
            if isinstance(rows, list):
                for idx, row in enumerate(rows):
                    _add(row, fallback_n=idx + 1)
    return ordered, by_n


def _cited_source_view(row: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for key in CITED_SOURCE_KEYS:
        if key == "n":
            out[key] = row.get("n")
        elif key in ("pmid",):
            out[key] = _clean_pmid(row.get(key))
        elif key in ("doi",):
            out[key] = _clean_doi(row.get(key))
        else:
            out[key] = _string(row.get(key))
    return out


def _citation_source_text(rows: Iterable[Dict[str, Any]]) -> str:
    parts: List[str] = []
    for row in rows:
        for key in SOURCE_TEXT_KEYS:
            value = row.get(key)
            if value not in (None, ""):
                text = _string(value)
                if text:
                    parts.append(text)
    return "\n".join(parts)


def _observed_evidence_text(observed: Optional[List[Dict[str, Any]]]) -> str:
    parts: List[str] = []
    total = 0
    for item in observed or []:
        if not isinstance(item, dict) or item.get("is_error"):
            continue
        payload = item.get("payload")
        chunk = ""
        if payload is not None:
            try:
                chunk = json.dumps(payload, ensure_ascii=False, sort_keys=True)
            except (TypeError, ValueError):
                chunk = str(payload)
        if not chunk:
            text = item.get("text")
            if isinstance(text, str):
                chunk = text
        if not chunk:
            continue
        if len(chunk) > 60000:
            chunk = chunk[:60000]
        parts.append(chunk)
        total += len(chunk)
        if total >= 240000:
            break
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Token / number / identifier matching
# ---------------------------------------------------------------------------

def _stem_english(word: str) -> str:
    if len(word) >= 4 and word.endswith("s") and not word.endswith(
            ("ss", "us", "is")):
        return word[:-1]
    return word


def _lexical_tokens(text: str) -> set:
    value = MARKER_RE.sub(" ", str(text or "")).casefold()
    tokens = set()
    for match in WORD_RE.finditer(value):
        word = match.group(0).strip("-_'")
        if len(word) < 2 or word in STOPWORDS:
            continue
        stemmed = _stem_english(word)
        if stemmed not in STOPWORDS:
            tokens.add(stemmed)
    for match in CJK_RE.finditer(value):
        run = match.group(0)
        if len(run) == 1:
            tokens.add(run)
        else:
            for i in range(len(run) - 1):
                tokens.add(run[i:i + 2])
    return tokens


def _norm_number(value: str) -> str:
    raw = str(value or "").strip().strip(",.;").replace(",", "").strip()
    raw = re.sub(r"[\u00a0\u202f ]+", "", raw)
    if not raw:
        return ""
    if "." in raw:
        whole, _, frac = raw.partition(".")
        whole_n = whole.lstrip("0") or "0"
        if frac and set(frac) <= {"0"}:
            return whole_n
        return whole_n + "." + frac
    return raw.lstrip("0") or "0"


def _extract_numbers(text: str) -> List[str]:
    value = MARKER_RE.sub(" ", str(text or ""))
    # Mask accession / DOI / PMID spans: their embedded digits are
    # identifiers, not standalone count claims.
    value = ACCESSION_RE.sub(" ", value)
    value = DOI_RE.sub(" ", value)
    value = PMID_RE.sub(" ", value)
    # Collapse space/NBSP separated thousands: "2 994" -> "2994".
    value = re.sub(r"(?<=\d)[ \u00a0\u202f]+(?=\d{3}(?!\d))", "", value)
    out: List[str] = []
    seen = set()
    for match in NUMBER_RE.finditer(value):
        token = match.group(0).strip(",.")
        norm = _norm_number(token)
        if not norm or norm in seen:
            continue
        seen.add(norm)
        out.append(token)
    return out


def _norm_identifier_parts(text: str) -> Tuple[List[str], List[str], List[str]]:
    accessions: List[str] = []
    dois: List[str] = []
    pmids: List[str] = []
    seen_acc = set()
    seen_doi = set()
    seen_pmid = set()
    for match in ACCESSION_RE.finditer(str(text or "")):
        raw = match.group(0)
        key = raw.casefold()
        if key not in seen_acc:
            seen_acc.add(key)
            accessions.append(raw)
    for match in DOI_RE.finditer(str(text or "")):
        raw = _clean_doi(match.group(0))
        key = raw.casefold()
        if key and key not in seen_doi:
            seen_doi.add(key)
            dois.append(raw)
    for match in PMID_RE.finditer(str(text or "")):
        raw = match.group(1)
        if raw not in seen_pmid:
            seen_pmid.add(raw)
            pmids.append(raw)
    return accessions, dois, pmids


def _extract_identifiers(text: str) -> List[Tuple[str, str]]:
    accessions, dois, pmids = _norm_identifier_parts(text)
    out: List[Tuple[str, str]] = []
    for acc in accessions:
        out.append(("accession", acc))
    for doi in dois:
        out.append(("doi", doi))
    for pmid in pmids:
        out.append(("pmid", pmid))
    return out


def _identifier_in_evidence(kind: str, value: str, evidence: str) -> bool:
    ev = str(evidence or "")
    ev_low = ev.casefold()
    if kind == "accession":
        pattern = r"(?<![A-Za-z0-9_.])%s(?![A-Za-z0-9_])" % re.escape(value)
        return bool(re.search(pattern, ev, re.IGNORECASE))
    if kind == "doi":
        needle = value.casefold()
        if needle in ev_low:
            return True
        # DOI in evidence may carry an escaped slash or URL prefix; direct
        # substring covers both because the needle has no prefix.
        return False
    if kind == "pmid":
        return bool(re.search(r"(?<!\d)%s(?!\d)" % re.escape(value), ev))
    return False


def _number_in_evidence(value: str, evidence: str) -> bool:
    target = _norm_number(value)
    if not target:
        return False
    ev = str(evidence or "")
    compact = re.sub(r"(?<=\d)[,\u00a0 ](?=\d{3}(?!\d))", "", ev)
    for token in _extract_numbers(ev) + _extract_numbers(compact):
        if _norm_number(token) == target:
            return True
    return False


# ---------------------------------------------------------------------------
# Optional NLI
# ---------------------------------------------------------------------------

def _parse_nli_value(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        if isinstance(value, bool):
            return 1.0 if value else 0.0
        return None
    if isinstance(value, (int, float)):
        try:
            score = float(value)
        except (TypeError, ValueError):
            return None
        if score != score:  # NaN
            return None
        return max(0.0, min(1.0, score))
    if isinstance(value, dict):
        # Numeric entailment first, then a generic score/probability field.
        for key in ("entailment", "entailment_score"):
            if key in value:
                raw = value.get(key)
                if isinstance(raw, (int, float)) and not isinstance(raw, bool):
                    return _parse_nli_value(raw)
                if isinstance(raw, str):
                    try:
                        return _parse_nli_value(float(raw.strip()))
                    except ValueError:
                        pass
        for key in ("score", "probability", "prob", "entailment_probability"):
            if key in value:
                parsed = _parse_nli_value(value.get(key))
                if parsed is not None:
                    return parsed
        for key in ("entailment", "label", "prediction"):
            if key in value:
                parsed = _parse_nli_value(value.get(key))
                if parsed is not None:
                    return parsed
        return None
    if isinstance(value, str):
        text = value.strip()
        try:
            score = float(text)
        except ValueError:
            low = text.lower()
            if low in ("entailment", "entailed", "true", "yes"):
                return 1.0
            if low in ("contradiction", "neutral", "false", "no"):
                return 0.0
            return None
        return max(0.0, min(1.0, score))
    return None


def _call_nli_fn(
    nli_fn: Callable[[str, str], Optional[float]],
    premise: str,
    hypothesis: str,
) -> Optional[float]:
    try:
        result = nli_fn(premise, hypothesis)
    except Exception:  # noqa: BLE001 - optional NLI must never crash
        return None
    return _parse_nli_value(result)


def _call_env_nli(url: str, premise: str, hypothesis: str) -> Optional[float]:
    try:
        import requests  # lazy import: module works without requests installed
    except Exception:  # noqa: BLE001
        return None
    try:
        resp = requests.post(
            url,
            json={"premise": str(premise or "")[:12000],
                  "hypothesis": str(hypothesis or "")[:4000]},
            timeout=5,
        )
        if getattr(resp, "status_code", 500) >= 400:
            return None
        data = resp.json()
    except Exception:  # noqa: BLE001 - network/parse failures fall back to rule
        return None
    return _parse_nli_value(data)


# ---------------------------------------------------------------------------
# Claim evaluation
# ---------------------------------------------------------------------------

def _uncited_high_risk(claim: str, numbers: List[str],
                       identifiers: List[Tuple[str, str]]) -> bool:
    if numbers or identifiers:
        return True
    return bool(FACT_VERB_RE.search(claim))


def _compute_classification(
    score: float,
    lexical_overlap: float,
    missing_identifiers: List[str],
    missing_numbers: List[str],
    has_numbers: bool,
    number_matched: int,
) -> Tuple[str, List[str]]:
    limitations: List[str] = []
    if missing_identifiers:
        limitations.append(
            "identifier not found in cited evidence: %s"
            % ", ".join(missing_identifiers[:5]))
        return "unsupported", limitations
    if score >= 0.55 and not missing_numbers:
        return "supported", limitations
    if missing_numbers:
        limitations.append(
            "number not found in cited evidence: %s"
            % ", ".join(missing_numbers[:5]))
    if score >= 0.2 or lexical_overlap > 0.0 or (has_numbers and number_matched > 0):
        if score < 0.55 and not missing_numbers:
            limitations.append("low lexical overlap with cited source")
        return "partial", limitations
    limitations.append("insufficient lexical overlap with cited source")
    return "unsupported", limitations


def _observed_derived_numbers(observed: Optional[List[Dict[str, Any]]]) -> set:
    """Collect sums of complete numeric columns returned by tools.

    Example: aggregate rows 6 + 5 + 3 verify a claim of 14 even when the
    literal string "14" does not appear in the payload.  Only numeric fields
    that look like counts are considered; identifiers/years are ignored.
    """
    out = set()

    def numeric_value(value: Any) -> Optional[int]:
        if isinstance(value, bool):
            return None
        if isinstance(value, int):
            return value if value >= 0 else None
        if isinstance(value, float) and value.is_integer() and value >= 0:
            return int(value)
        return None

    def looks_like_count(key: str) -> bool:
        low = str(key or "").casefold()
        return (low in {"count", "total", "records", "num_hosts", "numhosts", "pairs",
                        "triplets", "hits", "rows", "n", "value"}
                or low.startswith(("n_", "num_")) or low.endswith(("_count", "_n", "_total")))

    def walk(obj: Any) -> None:
        if isinstance(obj, dict):
            for key, value in obj.items():
                if isinstance(value, list) and value and all(isinstance(r, dict) for r in value[:20]):
                    rows = [r for r in value[:200] if isinstance(r, dict)]
                    fields = set()
                    for row in rows[:60]:
                        for rk, rv in row.items():
                            if looks_like_count(rk) and numeric_value(rv) is not None:
                                fields.add(rk)
                    for field in fields:
                        vals = [numeric_value(r.get(field)) for r in rows[:200]]
                        vals = [v for v in vals if v is not None]
                        if len(vals) >= 2:
                            total = sum(vals)
                            if total > 0:
                                out.add(total)
                walk(value)
        elif isinstance(obj, list):
            for entry in obj:
                walk(entry)

    for item in observed or []:
        if not isinstance(item, dict) or item.get("is_error"):
            continue
        payload = item.get("payload")
        if payload is not None:
            walk(payload)
    return out


_ARITH_EXPR_RE = re.compile(
    r"([0-9][0-9,\.\s+\-*/×÷−]*?)\s*(=|≈)\s*([0-9][0-9,\.]*)"
)
_ARITH_PAREN_RE = re.compile(r"[\(（]\s*([0-9][0-9,\.\s+\-*/×÷−]*?)\s*[\)）]")


def _eval_arith(expr: str) -> Optional[float]:
    import ast

    tokens = re.findall(r"\d[\d,]*(?:\.\d+)?|[()+\-*/×÷−]", str(expr or ""))
    if len(tokens) < 3:
        return None
    parts = []
    for tok in tokens:
        if tok in {"+", "-", "*", "/", "(", ")"}:
            parts.append(tok)
        elif tok in {"×", "÷", "−"}:
            parts.append({"×": "*", "÷": "/", "−": "-"}[tok])
        else:
            clean = tok.replace(",", "")
            if not clean:
                return None
            parts.append(clean)
    text = " ".join(parts)
    if not re.fullmatch(r"[0-9\.\s+\-*/()]+", text):
        return None
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError:
        return None
    allowed = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Add,
               ast.Sub, ast.Mult, ast.Div, ast.UAdd, ast.USub)

    def walk(node: Any) -> float:
        if not isinstance(node, allowed):
            raise ValueError("unsupported")
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.UnaryOp):
            val = walk(node.operand)
            return -val if isinstance(node.op, ast.USub) else val
        if isinstance(node, ast.BinOp):
            left, right = walk(node.left), walk(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                return left / right
        raise ValueError("unsupported")

    try:
        return walk(tree)
    except (ValueError, ZeroDivisionError, OverflowError):
        return None


def _arithmetic_verified_numbers(claim: str) -> set:
    """Numbers in a claim that are arithmetically derived inside the claim.

    Supports equations such as ``2,994 ÷ 34 ≈ 88``, ``23 + 1 = 24``,
    ``3,445 − 388 = 3,057`` and parenthetical sums such as ``(6+6+6+6+6)``
    when the result also appears in the claim.
    """
    out = set()
    raw = str(claim or "")
    # Remove labelled parentheses such as （seg3） so they do not pollute
    # arithmetic tokenization; keep pure arithmetic parentheses.
    cleaned = re.sub(r"[（(][^（）()]*[\u4e00-\u9fffA-Za-z_][^（）()]*[）)]", " ", raw)
    claim_nums = {_norm_number(tok) for tok in _extract_numbers(cleaned)}
    for match in _ARITH_EXPR_RE.finditer(cleaned):
        expr, op, result = match.group(1), match.group(2), match.group(3)
        value = _eval_arith(expr)
        if value is None:
            continue
        target_raw = _norm_number(result)
        try:
            target = float(target_raw)
        except ValueError:
            continue
        tail = cleaned[match.end():match.end() + 2]
        if tail.lstrip().startswith(("%", "％")):
            value = value * 100.0
        if op == "≈":
            tol = 0.51
        elif "." in target_raw:
            decimals = len(target_raw.split(".", 1)[1])
            tol = 0.5 * (10 ** (-decimals)) + 1e-9
        else:
            tol = 1e-6
        if abs(value - target) <= tol:
            out.add(target_raw)
    for match in _ARITH_PAREN_RE.finditer(raw):
        expr = match.group(1)
        if not re.search(r"[+*/×÷−-]", expr):
            continue
        value = _eval_arith(expr)
        if value is None:
            continue
        if abs(value - round(value)) <= 1e-6:
            key = _norm_number(str(int(round(value))))
            if key in claim_nums:
                out.add(key)
    # Approximate percentages derived from two counts in the same claim,
    # e.g. "~95% ... (n_none 256)" together with total 268.
    pct_matches = list(re.finditer(r"(~|≈|约|about|approx\.?)?\s*(\d+(?:\.\d+)?)\s*[%％]", raw))
    if pct_matches:
        plain_nums = []
        for tok in _extract_numbers(raw):
            norm = _norm_number(tok)
            try:
                plain_nums.append(float(norm))
            except ValueError:
                pass
        for pm in pct_matches:
            target = float(pm.group(2))
            approx = bool(pm.group(1))
            tol = 2.0 if approx else 0.6
            for i, a in enumerate(plain_nums):
                for b in plain_nums:
                    if b <= 0 or a == b:
                        continue
                    if abs((a / b * 100.0) - target) <= tol:
                        out.add(_norm_number(pm.group(2)))
                        break
                if _norm_number(pm.group(2)) in out:
                    break
    return out


def _cross_lingual_profile(claim: str, evidence_text: str,
                           evidence_tokens: set) -> Dict[str, Any]:
    """Latin/anchor overlap for CJK claims checked against English evidence."""
    claim_latin = {
        _stem_english(w.casefold())
        for w in WORD_RE.findall(str(claim or ""))
        if len(w) >= 3 and w.casefold() not in STOPWORDS
    }
    matched_latin = claim_latin & evidence_tokens
    latin_ratio = (len(matched_latin) / float(len(claim_latin))) if claim_latin else None
    cjk_chars = sum(len(m) for m in CJK_RE.findall(str(claim or "")))
    evidence_has_cjk = bool(CJK_RE.search(str(evidence_text or "")))
    cross_lingual = cjk_chars >= 8 and not evidence_has_cjk
    return {
        "latin_tokens": claim_latin,
        "latin_matched": matched_latin,
        "latin_ratio": latin_ratio,
        "cjk_chars": cjk_chars,
        "cross_lingual": cross_lingual,
    }


def evaluate_claims(
    answer: str,
    citations: Optional[List[Dict[str, Any]]] = None,
    observed: Optional[List[Dict[str, Any]]] = None,
    *,
    nli_fn: Optional[Callable[[str, str], Optional[float]]] = None,
    use_env_nli: bool = True,
    verified_numbers: Optional[Iterable[str]] = None,
) -> List[Dict[str, Any]]:
    """Build per-claim citation-support records for ``answer``.

    ``citations`` rows come from the turn citation registry; ``observed`` is
    the list of tool observations (``tool``/``payload``/``text``/``is_error``).
    Citation rows embedded in observed payloads are also collected and
    deduplicated by ``n``.
    """
    claims = split_claims(answer)
    if not claims:
        return []

    cit_rows, by_n = _collect_citations(citations, observed)
    observed_text = _observed_evidence_text(observed)
    env_url = os.environ.get("PVDB_CLAIM_NLI_URL", "").strip()
    verified_number_set = {
        _norm_number(str(x)) for x in (verified_numbers or []) if str(x or "").strip()
    }
    derived_number_set = verified_number_set | {
        str(n) for n in _observed_derived_numbers(observed)
    }
    answer_derived_numbers = derived_number_set | _arithmetic_verified_numbers(answer)

    records: List[Dict[str, Any]] = []
    for index, claim in enumerate(claims, 1):
        markers = extract_claim_citations(claim)
        cited_rows = [by_n[n] for n in markers if n in by_n]
        cited_sources = [_cited_source_view(row) for row in cited_rows]
        limitations: List[str] = []
        method = "rule"

        # Numbers/identifiers are needed for both branches (risk + matching).
        numbers = _extract_numbers(claim)
        identifiers = _extract_identifiers(claim)
        claim_derived = answer_derived_numbers | _arithmetic_verified_numbers(claim)

        if not markers:
            # Answers from tool-calling turns often omit [n] markers.  Align
            # uncited claims against the tool observations of the same turn
            # instead of blanket-flagging every factual sentence as high risk.
            if observed_text:
                evidence_text = observed_text
                claim_tokens = _lexical_tokens(claim)
                evidence_tokens = _lexical_tokens(evidence_text)
                lexical_overlap = (
                    len(claim_tokens & evidence_tokens) / float(len(claim_tokens))
                    if claim_tokens else 0.0
                )
                xl = _cross_lingual_profile(claim, evidence_text, evidence_tokens)
                effective_overlap = lexical_overlap
                if xl["cross_lingual"]:
                    effective_overlap = (
                        xl["latin_ratio"] if xl["latin_ratio"] is not None else 0.0
                    )
                missing_identifiers: List[str] = []
                for kind, value in identifiers:
                    if not _identifier_in_evidence(kind, value, evidence_text):
                        label = ("DOI:" + value) if kind == "doi" else (
                            ("PMID:" + value) if kind == "pmid" else value)
                        missing_identifiers.append(label)
                missing_numbers: List[str] = []
                for token in numbers:
                    if _norm_number(token) in claim_derived or token in verified_number_set:
                        continue
                    if not _number_in_evidence(token, evidence_text):
                        if token not in missing_numbers:
                            missing_numbers.append(token)
                number_matched = len(numbers) - len(missing_numbers)
                weights: List[Tuple[float, float]] = [(0.5, effective_overlap)]
                if identifiers:
                    identifier_match = (len(identifiers) - len(missing_identifiers)) / float(len(identifiers))
                    weights.append((0.3, identifier_match))
                if numbers:
                    number_match = number_matched / float(len(numbers))
                    weights.append((0.2, number_match))
                total_weight = sum(w for w, _ in weights) or 1.0
                score = sum(w * value for w, value in weights) / total_weight
                if missing_identifiers:
                    score = min(score, 0.25)
                score = max(0.0, min(1.0, score))
                status, rule_limits = _compute_classification(
                    score, effective_overlap, missing_identifiers, missing_numbers,
                    bool(numbers), number_matched)
                limitations = ["no citation marker"] + list(rule_limits)
                if (xl["cross_lingual"] and not missing_identifiers
                        and not missing_numbers):
                    if not xl["latin_tokens"] and not numbers:
                        status = "not_checkable"
                        limitations = ["no citation marker",
                                       "cross-lingual claim requires manual/NLI check"]
                    elif xl["latin_ratio"] is not None and xl["latin_ratio"] >= 0.5:
                        status = "supported"
                        limitations = ["no citation marker"]
                if (status == "partial" and not missing_identifiers
                        and not missing_numbers):
                    if score >= 0.35:
                        status = "supported"
                        limitations = ["no citation marker"]
                    elif not numbers and not identifiers:
                        status = "not_checkable"
                        limitations = ["no citation marker",
                                       "low lexical overlap with tool observations; manual/NLI review recommended"]
                if (status == "unsupported" and not numbers and not identifiers
                        and not missing_identifiers and _is_meta_or_limitation(claim)):
                    status = "not_checkable"
                    limitations = ["no citation marker", "meta/limitation statement"]
                large_missing_number = False
                for token in missing_numbers:
                    try:
                        if abs(float(_norm_number(token))) >= 50:
                            large_missing_number = True
                            break
                    except ValueError:
                        large_missing_number = True
                high_risk = bool(
                    missing_identifiers
                    or (missing_numbers and large_missing_number)
                    or (status == "unsupported" and not _is_meta_or_limitation(claim)
                        and (bool(numbers) or bool(identifiers)
                             or (len(claim) >= 40 and bool(FACT_VERB_RE.search(claim)))))
                )
                records.append({
                    "id": "claim_%d" % index,
                    "claim": claim,
                    "citations": [],
                    "cited_sources": [],
                    "support_status": status,
                    "support_score": round(float(score), 4),
                    "method": "rule+observed",
                    "limitations": limitations,
                    "high_risk": high_risk,
                })
            else:
                high_risk_uncited = (
                    not _is_meta_or_limitation(claim)
                    and bool(numbers)
                )
                records.append({
                    "id": "claim_%d" % index,
                    "claim": claim,
                    "citations": [],
                    "cited_sources": [],
                    "support_status": "not_checkable",
                    "support_score": 0.0,
                    "method": "rule",
                    "limitations": ["no citation marker", "no cited or observed evidence"],
                    "high_risk": bool(high_risk_uncited),
                })
            continue

        invalid_markers = [n for n in markers if n not in by_n]
        if invalid_markers:
            limitations.append(
                "invalid citation marker(s): %s"
                % ", ".join("[%d]" % n for n in invalid_markers))
            records.append({
                "id": "claim_%d" % index,
                "claim": claim,
                "citations": markers,
                "cited_sources": cited_sources,
                "support_status": "unsupported",
                "support_score": 0.0,
                "method": "rule",
                "limitations": limitations,
                "high_risk": True,
            })
            continue

        source_text = _citation_source_text(cited_rows)
        evidence_text = "\n".join(p for p in (source_text, observed_text) if p)

        # Lexical overlap: English content words + CJK bigrams.
        claim_tokens = _lexical_tokens(claim)
        evidence_tokens = _lexical_tokens(evidence_text)
        if claim_tokens:
            lexical_overlap = len(claim_tokens & evidence_tokens) / float(len(claim_tokens))
        else:
            lexical_overlap = 0.0
        xl = _cross_lingual_profile(claim, evidence_text, evidence_tokens)
        effective_overlap = lexical_overlap
        if xl["cross_lingual"]:
            effective_overlap = (
                xl["latin_ratio"] if xl["latin_ratio"] is not None else 0.0
            )

        # Identifier match: every accession/DOI/PMID must be in evidence.
        missing_identifiers: List[str] = []
        for kind, value in identifiers:
            if not _identifier_in_evidence(kind, value, evidence_text):
                label = ("DOI:" + value) if kind == "doi" else (
                    ("PMID:" + value) if kind == "pmid" else value)
                missing_identifiers.append(label)
        if identifiers:
            identifier_match = (len(identifiers) - len(missing_identifiers)) / float(len(identifiers))
        else:
            identifier_match = 1.0

        # Number match: every number (excluding citation markers) must appear.
        missing_numbers: List[str] = []
        for token in numbers:
            if _norm_number(token) in claim_derived:
                continue
            if not _number_in_evidence(token, evidence_text):
                if token not in missing_numbers:
                    missing_numbers.append(token)
        if numbers:
            number_match = (len(numbers) - len(missing_numbers)) / float(len(numbers))
        else:
            number_match = 1.0
        number_matched = len(numbers) - len(missing_numbers)

        # Weighted score; absent components are excluded and weights renormed.
        weights: List[Tuple[float, float]] = [(0.5, effective_overlap)]
        if identifiers:
            weights.append((0.3, identifier_match))
        if numbers:
            weights.append((0.2, number_match))
        total_weight = sum(w for w, _ in weights) or 1.0
        score = sum(w * value for w, value in weights) / total_weight
        if missing_identifiers:
            # Critical identifier mismatch cannot be rescued by lexical overlap.
            score = min(score, 0.25)
        score = max(0.0, min(1.0, score))

        status, rule_limits = _compute_classification(
            score, effective_overlap, missing_identifiers, missing_numbers,
            bool(numbers), number_matched)
        limitations.extend(rule_limits)
        if (xl["cross_lingual"] and not missing_identifiers
                and not missing_numbers):
            if not xl["latin_tokens"] and not numbers:
                status = "not_checkable"
                limitations = ["cross-lingual claim requires manual/NLI check"]
            elif xl["latin_ratio"] is not None and xl["latin_ratio"] >= 0.5:
                status = "supported"
                limitations = [x for x in limitations
                               if "low lexical overlap" not in x]

        # Best-effort NLI blending.
        nli_score: Optional[float] = None
        nli_attempted = False
        if nli_fn is not None:
            nli_attempted = True
            nli_score = _call_nli_fn(nli_fn, evidence_text, claim)
        elif use_env_nli and env_url:
            nli_attempted = True
            nli_score = _call_env_nli(env_url, evidence_text, claim)

        if nli_score is not None:
            method = "rule+nli"
            blended = 0.7 * score + 0.3 * nli_score
            blended = max(0.0, min(1.0, blended))
            score = round(blended, 4)
            if missing_identifiers:
                status = "unsupported"
            else:
                new_status, new_limits = _compute_classification(
                    score, lexical_overlap, missing_identifiers, missing_numbers,
                    bool(numbers), number_matched)
                # Keep only missing-value limitations from the rule pass; drop
                # generic low-overlap wording if NLI lifted the score.
                limitations = [x for x in limitations
                               if x.startswith("identifier ") or x.startswith("number ")]
                limitations.extend(new_limits)
                status = new_status
        elif nli_attempted:
            limitations.append("NLI unavailable; fell back to rule-based scoring")

        high_risk = (
            status == "unsupported"
            and (bool(numbers) or bool(identifiers) or len(claim) >= 40)
        )

        records.append({
            "id": "claim_%d" % index,
            "claim": claim,
            "citations": markers,
            "cited_sources": cited_sources,
            "support_status": status,
            "support_score": round(float(score), 4),
            "method": method,
            "limitations": limitations,
            "high_risk": bool(high_risk),
        })
    return records


def summarize_claims(claims: Optional[List[Dict[str, Any]]]) -> Dict[str, Any]:
    """Aggregate claim-support counts and citation support rate."""
    rows = [c for c in (claims or []) if isinstance(c, dict)]
    counts = {"supported": 0, "partial": 0, "unsupported": 0, "not_checkable": 0}
    high_risk = 0
    for row in rows:
        status = str(row.get("support_status") or "not_checkable")
        if status not in counts:
            counts["not_checkable"] += 1
        else:
            counts[status] += 1
        if row.get("high_risk"):
            high_risk += 1
    checkable = counts["supported"] + counts["partial"] + counts["unsupported"]
    rate: Optional[float] = None
    if checkable:
        rate = round(counts["supported"] / float(checkable), 4)
    return {
        "total": len(rows),
        "supported": counts["supported"],
        "partial": counts["partial"],
        "unsupported": counts["unsupported"],
        "not_checkable": counts["not_checkable"],
        "checkable": checkable,
        "citation_support_rate": rate,
        "unsupported_count": counts["unsupported"],
        "high_risk_count": high_risk,
    }


__all__ = [
    "split_claims",
    "extract_claim_citations",
    "evaluate_claims",
    "summarize_claims",
]
