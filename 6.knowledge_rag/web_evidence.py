#!/usr/bin/env python3
"""Keyless-by-default web / literature evidence for the research agent.

Purpose
-------
Give the PlantVirusDB research agent a small, dependency-light way to (a) find
literature / web pages for a question and (b) pull the paragraphs that actually
mention the question's terms out of a page.  There are **no LLM calls** here:
ranking and excerpt selection are deterministic term counting, so results are
reproducible and cheap.

Providers
---------
Search
    * ``SERPER_KEY_ID`` set   -> Google results via https://google.serper.dev/search
    * otherwise (default)     -> Europe PMC REST, free and keyless
Visit
    * ``JINA_API_KEYS`` set   -> https://r.jina.ai/<url> reader output
    * otherwise (default)     -> direct HTTP GET + tiny HTML text extractor

Environment
-----------
``PVDB_WEB_EVIDENCE``    "1" (default) enables the module, "0" disables it and
                         makes every public call network-free.
``PVDB_WEB_TIMEOUT``     per-request timeout in seconds (default 8).
``PVDB_WEB_MAX_VISITS``  pages fetched per ``search_and_visit`` (default 2);
                         remaining results are filled from search abstracts.
``SERPER_KEY_ID``        optional Serper API key (never logged or returned).
``JINA_API_KEYS``        optional Jina Reader key(s), comma-separated; the first
                         non-empty key is used (never logged or returned).

Public interface
----------------
``status()``, ``search()``, ``visit()``, ``search_and_visit()`` -- see their
docstrings for the exact dict shapes.

Safety
------
``visit()`` only accepts public http/https URLs: private, loopback, link-local
and single-label (intranet) hosts are rejected, redirects are re-validated, and
responses are capped at 2 MB.  All failures come back as data (``ok=False`` /
empty list); nothing in this module raises at the API boundary.
"""

from __future__ import annotations

import datetime as _dt
import ipaddress
import json
import os
import re
import urllib.parse
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:  # requests is already used across the project; keep a stdlib fallback anyway.
    import requests
except Exception:  # pragma: no cover - exercised only on minimal installs
    requests = None  # type: ignore[assignment]
    import urllib.error as _urllib_error
    import urllib.request as _urllib_request

__all__ = ["status", "search", "visit", "search_and_visit", "USER_AGENT"]

# ---------------------------------------------------------------- constants

USER_AGENT = "PlantVirusDB-WebEvidence/1.0 (+http://39.106.101.94/)"

EPMC_SEARCH_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
EPMC_FULLTEXT_XML = "https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/fullTextXML"
EPMC_ARTICLE_URL = "https://europepmc.org/article/{source}/{article_id}"
DOI_URL = "https://doi.org/{doi}"
SERPER_SEARCH_URL = "https://google.serper.dev/search"
JINA_READER_URL = "https://r.jina.ai/{url}"

MAX_BYTES = 2 * 1024 * 1024          # hard cap on a fetched response body
MAX_TEXT_CHARS = 200_000             # cap before paragraph scoring
MAX_REDIRECTS = 3
DEFAULT_TIMEOUT = 8.0
DEFAULT_MAX_VISITS = 2
DEFAULT_MAX_CHARS = 4000
SNIPPET_RATIONAL = "search snippet only"

_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "text/plain;q=0.8,*/*;q=0.5"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

_STOPWORDS = set(
    """
    a an and are as at be been but by can could did do does for from had has have
    how i if in into is it its may might must no nor not of on or our should so
    such than that the their them then there these they this those to too under
    up was we were what when where which who why will with would you your about
    after all also any because before between both during each few further more
    most other over same some only very via using used use new one two
    """.split()
)

_BLOCK_TAGS = {
    "address", "article", "aside", "blockquote", "br", "dd", "div", "dl", "dt",
    "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4",
    "h5", "h6", "header", "hr", "li", "main", "nav", "ol", "p", "pre", "section",
    "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul",
}
_SKIP_TAGS = {"script", "style", "noscript", "svg", "template", "iframe", "canvas", "math"}

_CJK_RE = re.compile(r"[\u4e00-\u9fff]{2,}")
_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9\-]*")
#: hostname suffixes that can never be a public web page
_PRIVATE_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa", ".lan")
#: loopback aliases that resolve locally and must never be fetched
_SPECIAL_HOSTS = {"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"}


# ---------------------------------------------------------------- basics


def _now() -> str:
    """UTC timestamp in ISO 8601 with a ``Z`` suffix."""
    return (
        _dt.datetime.now(_dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _collapse(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _clean_inline(text: Any) -> str:
    """Strip inline markup and entities from titles / abstracts."""
    s = re.sub(r"<[^>]{1,400}>", " ", str(text or ""))
    s = (
        s.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
        .replace("&quot;", '"').replace("&#39;", "'").replace("&apos;", "'")
        .replace("&nbsp;", " ")
    )
    return _collapse(s)


def _clean_doi(text: Any) -> str:
    doi = _collapse(text)
    doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", doi, flags=re.I)
    return doi.rstrip(".,;:)]}'\"").strip()


def _clamp_int(value: Any, low: int, high: int, default: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, n))


def _clamp_float(value: Any, low: float, high: float, default: float) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, n))


# ---------------------------------------------------------------- env config


def _enabled() -> bool:
    return str(os.environ.get("PVDB_WEB_EVIDENCE", "1")).strip().lower() not in {
        "0", "false", "no", "off", "",
    }


def _timeout() -> float:
    return _clamp_float(os.environ.get("PVDB_WEB_TIMEOUT"), 1.0, 60.0, DEFAULT_TIMEOUT)


def _max_visits() -> int:
    return _clamp_int(os.environ.get("PVDB_WEB_MAX_VISITS"), 0, 20, DEFAULT_MAX_VISITS)


def _serper_key() -> str:
    return str(os.environ.get("SERPER_KEY_ID", "") or "").strip()


def _jina_key() -> str:
    raw = str(os.environ.get("JINA_API_KEYS", "") or "")
    for key in raw.split(","):
        key = key.strip()
        if key:
            return key
    return ""


def _provider_name() -> str:
    return "serper" if _serper_key() else "europepmc"


def status() -> Dict[str, Any]:
    """Report configuration without touching the network or exposing keys.

    Returns ``{"enabled": bool, "providers": {"search": ..., "visit": ...},
    "note": str}`` where ``search`` is ``europepmc`` or ``serper`` and ``visit``
    is ``direct-html`` or ``jina``.
    """
    providers = {
        "search": _provider_name(),
        "visit": "jina" if _jina_key() else "direct-html",
    }
    if not _enabled():
        return {
            "enabled": False,
            "providers": providers,
            "note": "Web evidence disabled: PVDB_WEB_EVIDENCE=0 (no network calls will be made).",
        }
    search_note = (
        "Google via Serper (SERPER_KEY_ID)" if _serper_key()
        else "Europe PMC REST (free, no key required)"
    )
    visit_note = (
        "Jina Reader (JINA_API_KEYS)" if _jina_key()
        else "direct HTML fetch with built-in text extraction"
    )
    return {
        "enabled": True,
        "providers": providers,
        "note": (
            "Search: %s. Page visit: %s. Deterministic term-based extraction; no LLM calls."
            % (search_note, visit_note)
        ),
    }


# ---------------------------------------------------------------- HTTP layer


class _ShimResponse:  # pragma: no cover - only used when requests is absent
    def __init__(self, raw: bytes, status_code: int, headers: Dict[str, str]):
        self.content = raw
        self.status_code = status_code
        self.headers = headers
        self.encoding: Optional[str] = None

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", "replace")

    def json(self) -> Any:
        return json.loads(self.text)


class _ShimRequests:  # pragma: no cover - only used when requests is absent
    """Minimal requests-compatible GET/POST so the module works with stdlib only."""

    def _open(self, url: str, data: Optional[bytes] = None, headers: Optional[dict] = None,
              timeout: float = DEFAULT_TIMEOUT) -> "_ShimResponse":
        req = _urllib_request.Request(url, data=data, headers=dict(headers or {}))
        try:
            with _urllib_request.urlopen(req, timeout=timeout) as resp:
                return _ShimResponse(
                    resp.read(MAX_BYTES), int(getattr(resp, "status", 200)),
                    dict(resp.headers),
                )
        except _urllib_error.HTTPError as exc:
            return _ShimResponse(exc.read(MAX_BYTES), int(exc.code), dict(exc.headers or {}))

    def get(self, url: str, headers: Optional[dict] = None, timeout: float = DEFAULT_TIMEOUT,
            params: Optional[dict] = None, stream: bool = False,
            allow_redirects: bool = True) -> "_ShimResponse":
        if params:
            sep = "&" if "?" in url else "?"
            url = url + sep + urllib.parse.urlencode(params)
        return self._open(url, headers=headers, timeout=timeout)

    def post(self, url: str, headers: Optional[dict] = None, json: Any = None,
             timeout: float = DEFAULT_TIMEOUT) -> "_ShimResponse":
        data = (json.dumps(json) if json is not None else "").encode("utf-8")
        return self._open(url, data=data, headers=headers, timeout=timeout)


if requests is None:  # pragma: no cover
    requests = _ShimRequests()  # type: ignore[assignment]


def _resp_bytes(resp: Any) -> bytes:
    """Read a response body with a hard byte cap, tolerating simple fakes."""
    reader = getattr(resp, "iter_content", None)
    if callable(reader):
        chunks: List[bytes] = []
        total = 0
        try:
            for chunk in reader(chunk_size=65536):
                if not chunk:
                    continue
                chunks.append(chunk)
                total += len(chunk)
                if total >= MAX_BYTES:
                    break
        except Exception:
            chunks = []
        if chunks:
            return b"".join(chunks)[:MAX_BYTES]
    content = getattr(resp, "content", None)
    if isinstance(content, (bytes, bytearray)):
        return bytes(content)[:MAX_BYTES]
    return str(getattr(resp, "text", "") or "").encode("utf-8", "replace")[:MAX_BYTES]


def _decode_response(resp: Any) -> str:
    raw = _resp_bytes(resp)
    headers = getattr(resp, "headers", None) or {}
    try:
        ctype = headers.get("Content-Type") or headers.get("content-type") or ""
    except Exception:
        ctype = ""
    match = re.search(r"charset=([\w.\-]+)", str(ctype), re.I)
    charset = match.group(1) if match else (getattr(resp, "encoding", None) or "utf-8")
    try:
        return raw.decode(str(charset), "replace")
    except (LookupError, TypeError):
        return raw.decode("utf-8", "replace")


def _url_allowed(url: str) -> bool:
    """SSRF guard: only public http/https URLs are fetched.

    Rejects non-http schemes, credentials in the URL, loopback / private /
    link-local / reserved IP literals, ``*.localhost``-style suffixes and
    single-label (intranet) hostnames.  Redirect targets are re-checked with
    the same function.
    """
    try:
        parts = urllib.parse.urlsplit(str(url or ""))
    except Exception:
        return False
    if parts.scheme.lower() not in ("http", "https"):
        return False
    if parts.username or parts.password:
        return False
    host = (parts.hostname or "").strip().rstrip(".").lower()
    if not host or host in _SPECIAL_HOSTS:
        return False
    if host.endswith(_PRIVATE_SUFFIXES):
        return False
    if ":" in host:  # IPv6 literal
        try:
            return ipaddress.ip_address(host).is_global
        except ValueError:
            return False
    if re.fullmatch(r"\d+(?:\.\d+){0,3}", host):
        try:
            return ipaddress.ip_address(host).is_global
        except ValueError:
            return False  # shorthand like 127.1 / 0x7f.1 is ambiguous -> refuse
    if "." not in host:
        return False  # single-label intranet hostname
    return True


def _fetch(url: str, timeout: float) -> Tuple[Any, str]:
    """GET with manual redirect handling so every hop is SSRF-checked."""
    current = url
    for hop in range(MAX_REDIRECTS + 1):
        resp = requests.get(
            current, headers=_HEADERS, timeout=timeout, allow_redirects=False, stream=True
        )
        code = int(getattr(resp, "status_code", 0) or 0)
        if code in (301, 302, 303, 307, 308):
            headers = getattr(resp, "headers", None) or {}
            try:
                location = headers.get("Location") or headers.get("location") or ""
            except Exception:
                location = ""
            if not location:
                raise RuntimeError("redirect without Location header")
            if hop >= MAX_REDIRECTS:
                raise RuntimeError("too many redirects")
            nxt = urllib.parse.urljoin(current, str(location))
            if not _url_allowed(nxt):
                raise RuntimeError("redirect blocked: target is not a public http(s) URL")
            current = nxt
            continue
        if code >= 400:
            raise RuntimeError("HTTP %d" % code)
        return resp, current
    raise RuntimeError("too many redirects")


# ---------------------------------------------------------------- HTML text


class _VisibleTextParser(HTMLParser):
    """Collect visible text as paragraph-ish blocks, skipping non-content tags."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._in_title = False
        self._title_parts: List[str] = []
        self._buf: List[str] = []
        self._blocks: List[str] = []

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            self._skip_depth += 1
            return
        if tag == "title":
            self._in_title = True
            return
        if tag in _BLOCK_TAGS:
            self._flush()

    def handle_startendtag(self, tag: str, attrs: Any) -> None:
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            return
        if tag in _BLOCK_TAGS:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            if self._skip_depth:
                self._skip_depth -= 1
            return
        if tag == "title":
            self._in_title = False
            return
        if tag in _BLOCK_TAGS:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if self._in_title:
            self._title_parts.append(data)
            return
        self._buf.append(data)

    def _flush(self) -> None:
        block = _collapse(" ".join(self._buf))
        if block:
            self._blocks.append(block)
        self._buf = []

    def title(self) -> str:
        return _collapse(" ".join(self._title_parts))

    def blocks(self) -> List[str]:
        self._flush()
        return self._blocks


_SENTENCE_SPLIT = re.compile(r"(?<=[.!?\u3002\uff01\uff1f])\s+")


def _split_long(text: str, target: int = 1200) -> List[str]:
    """Split an over-long block on sentence boundaries (~``target`` chars)."""
    if len(text) <= target:
        return [text]
    chunks: List[str] = []
    current = ""
    for sentence in _SENTENCE_SPLIT.split(text):
        if not sentence:
            continue
        if current and len(current) + 1 + len(sentence) > target:
            chunks.append(current)
            current = sentence
        else:
            current = sentence if not current else current + " " + sentence
        if len(current) > target * 2:  # one monster sentence
            chunks.append(current)
            current = ""
    if current:
        chunks.append(current)
    return [chunk for chunk in chunks if chunk.strip()]


def _paragraphs(blocks: Sequence[str], min_len: int = 40) -> List[str]:
    """Normalise blocks into deduped, reasonably sized paragraphs."""
    out: List[str] = []
    seen = set()
    for block in blocks:
        for chunk in _split_long(_collapse(block)):
            key = chunk.lower()
            if len(chunk) < min_len or key in seen:
                continue
            seen.add(key)
            out.append(chunk)
    if not out:
        for block in blocks:
            chunk = _collapse(block)
            key = chunk.lower()
            if len(chunk) >= 8 and key not in seen:
                seen.add(key)
                out.append(chunk)
    return out


def _local_name(tag: Any) -> str:
    return str(tag).rsplit("}", 1)[-1].lower()


def _paragraphs_from_xml(xml_text: str) -> Tuple[str, List[str]]:
    """Extract title + body paragraphs from Europe PMC full-text XML."""
    root = ET.fromstring(xml_text)
    title = ""
    blocks: List[str] = []
    for element in root.iter():
        name = _local_name(element.tag)
        if name == "article-title" and not title:
            title = _collapse("".join(element.itertext()))
        elif name == "p":
            text = _collapse("".join(element.itertext()))
            if text:
                blocks.append(text)
    if not blocks:  # unusual article with no <p>: fall back to all text
        text = _collapse("".join(root.itertext()))
        if text:
            blocks.append(text)
    return title, _paragraphs(blocks)


def _clean_markdown(text: str) -> Tuple[str, str]:
    """Strip Jina Reader headers and light markdown syntax; return (title, body)."""
    title = ""
    body_lines: List[str] = []
    header_prefixes = (
        "Title:", "URL Source:", "Published Time:", "Markdown Content:",
        "Description:", "Warning:", "Author:",
    )
    for line in str(text or "").splitlines():
        stripped = line.strip()
        if stripped.startswith("Title:") and not title:
            title = stripped[len("Title:"):].strip()
            continue
        if stripped.startswith(header_prefixes):
            continue
        body_lines.append(line)
    body = "\n".join(body_lines)
    body = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", body)          # images
    body = re.sub(r"\[([^\]]{1,300})\]\([^)]*\)", r"\1", body)  # links -> text
    body = re.sub(r"^[ \t]*#{1,6}[ \t]*", "", body, flags=re.M)  # headings
    body = body.replace("**", "").replace("__", "").replace("`", "")
    body = re.sub(r"^[ \t]*[>*\-+][ \t]+", "", body, flags=re.M)  # list markers
    return _collapse(title), body


def _paragraphs_from_markdown(text: str) -> Tuple[str, List[str]]:
    title, body = _clean_markdown(text)
    blocks = [block for block in re.split(r"\n\s*\n", body) if block.strip()]
    if not blocks:  # single-paragraph reader output
        blocks = [line for line in body.splitlines() if line.strip()]
    return title, _paragraphs(blocks)


# ---------------------------------------------------------------- term matching


def _goal_terms(*texts: str) -> List[str]:
    """Lower-cased searchable terms from goal/query text (ASCII words + CJK runs)."""
    terms: List[str] = []
    seen = set()
    for text in texts:
        text = str(text or "")
        for match in re.finditer(r"[A-Za-z0-9][A-Za-z0-9\-]{2,}", text):
            word = match.group(0).lower().strip("-")
            if (
                len(word) >= 3
                and word not in _STOPWORDS
                and not word.isdigit()
                and word not in seen
            ):
                seen.add(word)
                terms.append(word)
        for match in _CJK_RE.finditer(text):
            word = match.group(0)
            if word not in seen:
                seen.add(word)
                terms.append(word)
    return terms[:40]


def _compile_terms(terms: Sequence[str]) -> List[Tuple[str, Optional[str]]]:
    """Prepare match keys: CJK runs stay substrings, ASCII terms get a 6-char stem.

    The stem lets ``transmission`` hit ``transmitted`` / ``transmits`` and
    ``aphid`` hit ``aphids`` -- deterministic recall, no NLP dependency.
    """
    compiled: List[Tuple[str, Optional[str]]] = []
    for term in terms:
        if _CJK_RE.fullmatch(term):
            compiled.append((term, None))
        else:
            compiled.append((term, term[:6] if len(term) >= 6 else ""))
    return compiled


def _term_hits(
    paragraph: str, compiled: Sequence[Tuple[str, Optional[str]]]
) -> List[Tuple[str, int]]:
    tokens = _TOKEN_RE.findall(paragraph.lower())
    hits: List[Tuple[str, int]] = []
    for term, prefix in compiled:
        if prefix is None:  # CJK: plain substring occurrences
            count = paragraph.count(term)
        else:
            count = 0
            for token in tokens:
                if token.startswith(term) or (prefix and token.startswith(prefix)):
                    count += 1
        if count:
            hits.append((term, count))
    return hits


def _select_evidence(
    paragraphs: Sequence[str],
    compiled: Sequence[Tuple[str, Optional[str]]],
    max_chars: int,
) -> Tuple[str, int, List[str], int]:
    """Pick the 2-4 highest-scoring paragraphs (document order).

    Returns ``(evidence, matched_paragraph_count, matched_terms, chosen_count)``.
    """
    if not paragraphs:
        return "", 0, [], 0
    scores: List[int] = []
    matched_terms: List[str] = []
    for paragraph in paragraphs:
        hits = _term_hits(paragraph, compiled)
        scores.append(sum(count for _, count in hits))
        for term, _ in hits:
            if term not in matched_terms:
                matched_terms.append(term)
    matched = [index for index, score in enumerate(scores) if score > 0]
    if matched:
        top = sorted(matched, key=lambda index: (-scores[index], index))[:4]
        if len(top) == 1 and len(paragraphs) > 1:
            neighbour = top[0] + 1 if top[0] + 1 < len(paragraphs) else top[0] - 1
            if neighbour >= 0:
                top.append(neighbour)
        chosen = sorted(set(top))
    else:
        chosen = list(range(min(3, len(paragraphs))))
    parts: List[str] = []
    total = 0
    for index in chosen:
        paragraph = paragraphs[index]
        room = max_chars - total - (2 if parts else 0)
        if room <= 80:
            break
        if len(paragraph) > room:
            cut = paragraph[:room]
            if " " in cut:
                cut = cut.rsplit(" ", 1)[0]
            paragraph = cut.rstrip(" ,;:") + " \u2026"
        parts.append(paragraph)
        total += len(paragraph) + (2 if len(parts) > 1 else 0)
    evidence = "\n\n".join(parts)
    if len(evidence) > max_chars:
        evidence = evidence[:max_chars]
    return evidence, len(matched), matched_terms, len(parts)


def _rational(matched_terms: Sequence[str], chosen: int) -> str:
    if matched_terms:
        shown = ", ".join("'%s'" % term for term in matched_terms[:5])
        return (
            "Matched %d query term(s) in the page text (%s); the excerpt keeps the %d "
            "paragraph(s) with the highest term density." % (len(matched_terms), shown, chosen)
        )
    return (
        "No query terms occurred in the fetched text; the excerpt is the first %d "
        "paragraph(s) of the page, kept for context." % max(chosen, 1)
    )


# ---------------------------------------------------------------- search


def _search_europepmc(query: str, top_k: int) -> List[Dict[str, Any]]:
    params = urllib.parse.urlencode(
        {"query": query, "format": "json", "pageSize": top_k, "resultType": "core"},
        quote_via=urllib.parse.quote,
    )
    resp = requests.get(EPMC_SEARCH_URL + "?" + params, headers=_HEADERS, timeout=_timeout())
    if int(getattr(resp, "status_code", 0) or 0) != 200:
        return []
    payload = resp.json()
    records = ((payload or {}).get("resultList") or {}).get("result") or []
    now = _now()
    out: List[Dict[str, Any]] = []
    for record in records[:top_k]:
        doi = _clean_doi(record.get("doi"))
        article_id = str(record.get("id") or "").strip()
        source = str(record.get("source") or "").strip() or "MED"
        url = DOI_URL.format(doi=doi) if doi else ""
        if not url and article_id:
            url = EPMC_ARTICLE_URL.format(source=source, article_id=article_id)
        journal = record.get("journalTitle") or ""
        if not journal:
            info = record.get("journalInfo") or {}
            journal = ((info.get("journal") or {}).get("title") or "")
        out.append(
            {
                "source": "europepmc",
                "title": _clean_inline(record.get("title")),
                "url": url,
                "doi": doi,
                "year": str(record.get("pubYear") or ""),
                "journal": _clean_inline(journal),
                "authors": _clean_inline(record.get("authorString")),
                "abstract": _clean_inline(record.get("abstractText")),
                "fetched_at": now,
            }
        )
    return out


def _year_from_date(value: Any) -> str:
    match = re.search(r"(?:19|20)\d{2}", str(value or ""))
    return match.group(0) if match else ""


def _doi_from_url(url: str) -> str:
    match = re.search(r"\b10\.\d{4,9}/[^\s\"'<>?#]+", str(url or ""))
    return _clean_doi(match.group(0)) if match else ""


def _search_serper(query: str, top_k: int) -> List[Dict[str, Any]]:
    key = _serper_key()
    if not key:
        return []
    headers = dict(_HEADERS)
    headers["X-API-KEY"] = key
    headers["Content-Type"] = "application/json"
    resp = requests.post(
        SERPER_SEARCH_URL,
        headers=headers,
        json={"q": query, "num": top_k},
        timeout=_timeout(),
    )
    if int(getattr(resp, "status_code", 0) or 0) != 200:
        return []
    payload = resp.json() or {}
    organic = payload.get("organic") or []
    now = _now()
    out: List[Dict[str, Any]] = []
    for item in organic[:top_k]:
        link = str(item.get("link") or "").strip()
        out.append(
            {
                "source": "serper",
                "title": _clean_inline(item.get("title")),
                "url": link,
                "doi": _doi_from_url(link),
                "year": _year_from_date(item.get("date")),
                "journal": "",
                "authors": "",
                "abstract": _clean_inline(item.get("snippet")),
                "fetched_at": now,
            }
        )
    return out


def _dedupe(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Drop records sharing a DOI or a URL while keeping their order."""
    seen_dois = set()
    seen_urls = set()
    out: List[Dict[str, Any]] = []
    for row in rows:
        doi = str(row.get("doi") or "").strip().lower()
        url = str(row.get("url") or "").strip().lower().rstrip("/")
        if not doi and not url:
            continue
        if (doi and doi in seen_dois) or (url and url in seen_urls):
            continue
        if doi:
            seen_dois.add(doi)
        if url:
            seen_urls.add(url)
        out.append(row)
    return out


def search(query: str, top_k: int = 5) -> List[Dict[str, Any]]:
    """Search the configured provider and return normalised records.

    Each record: ``source, title, url, doi, year, journal, authors, abstract,
    fetched_at``.  Returns ``[]`` when disabled, on any error, or on no hits.
    """
    q = _collapse(query)
    if not q or not _enabled():
        return []
    limit = _clamp_int(top_k, 1, 20, 5)
    try:
        if _serper_key():
            rows = _search_serper(q, limit)
        else:
            rows = _search_europepmc(q, limit)
    except Exception:
        return []
    try:
        rows = _dedupe([row for row in rows if row.get("url")])
    except Exception:
        return []
    return rows[:limit]


# ---------------------------------------------------------------- visit


def _pmcid_from_url(url: str) -> str:
    match = re.search(r"\b(PMC\d{3,})\b", str(url or ""), re.I)
    return match.group(1).upper() if match else ""


def _epmc_lookup_pmcid(doi: str, timeout: float) -> str:
    """Resolve a DOI to a PMCID through Europe PMC (keyless), or return ""."""
    if not doi:
        return ""
    params = urllib.parse.urlencode(
        {
            "query": 'DOI:"%s"' % doi,
            "format": "json",
            "pageSize": 1,
            "resultType": "lite",
        },
        quote_via=urllib.parse.quote,
    )
    try:
        resp = requests.get(EPMC_SEARCH_URL + "?" + params, headers=_HEADERS, timeout=timeout)
        if int(getattr(resp, "status_code", 0) or 0) != 200:
            return ""
        records = ((resp.json() or {}).get("resultList") or {}).get("result") or []
        return str(records[0].get("pmcid") or "") if records else ""
    except Exception:
        return ""


def _fetch_pmc_fulltext(pmcid: str, timeout: float) -> Optional[str]:
    """Return full-text XML for a PMCID, or None when unavailable."""
    try:
        resp, _ = _fetch(EPMC_FULLTEXT_XML.format(pmcid=pmcid), timeout)
        text = _decode_response(resp)
    except Exception:
        return None
    if not text.lstrip().startswith("<"):
        return None
    return text


def _empty_visit(url: str, error: Optional[str]) -> Dict[str, Any]:
    return {
        "ok": False,
        "url": str(url or ""),
        "title": "",
        "fetched_at": _now(),
        "rational": "",
        "evidence": "",
        "summary": "",
        "error": error,
    }


def visit(url: str, goal: str, max_chars: int = DEFAULT_MAX_CHARS) -> Dict[str, Any]:
    """Fetch one page and extract the paragraphs that mention ``goal`` terms.

    Returns ``{"ok", "url", "title", "fetched_at", "rational", "evidence",
    "summary", "error"}``.  Never raises: all failures are ``ok=False`` with a
    short ``error`` string.
    """
    raw = str(url or "").strip()
    if not raw:
        return _empty_visit("", "empty url")
    if not _url_allowed(raw):
        return _empty_visit(raw, "blocked: not a public http(s) URL")
    if not _enabled():
        return _empty_visit(raw, "web evidence disabled (PVDB_WEB_EVIDENCE=0)")

    budget = _clamp_int(max_chars, 200, 100_000, DEFAULT_MAX_CHARS)
    timeout = _timeout()

    title = ""
    paragraphs: List[str] = []
    try:
        if _jina_key():
            jina_url = JINA_READER_URL.format(url=raw)
            headers = dict(_HEADERS)
            headers["Authorization"] = "Bearer " + _jina_key()
            # r.jina.ai is a fixed public host; bypass _fetch's per-hop guard for it
            resp = requests.get(
                jina_url, headers=headers, timeout=timeout, allow_redirects=True, stream=True
            )
            code = int(getattr(resp, "status_code", 0) or 0)
            if code >= 400:
                raise RuntimeError("HTTP %d from Jina Reader" % code)
            title, paragraphs = _paragraphs_from_markdown(_decode_response(resp))
        else:
            pmcid = _pmcid_from_url(raw)
            if not pmcid:
                # doi.org / publisher URLs: resolve to a PMCID so the keyless
                # Europe PMC open full text can be used instead of a paywall.
                pmcid = _epmc_lookup_pmcid(_doi_from_url(raw), timeout)
            if pmcid:
                xml_text = _fetch_pmc_fulltext(pmcid, timeout)
                if xml_text:
                    try:
                        title, paragraphs = _paragraphs_from_xml(xml_text)
                    except ET.ParseError:
                        title, paragraphs = "", []
            if not paragraphs:
                resp, _ = _fetch(raw, timeout)
                text = _decode_response(resp)[:MAX_TEXT_CHARS]
                parser = _VisibleTextParser()
                parser.feed(text)
                parser.close()
                title = parser.title() or title
                paragraphs = _paragraphs(parser.blocks())
    except Exception as exc:  # noqa: BLE001 - API boundary must never raise
        message = str(exc).strip() or exc.__class__.__name__
        return _empty_visit(raw, "fetch failed: " + message[:200])

    if not paragraphs:
        return _empty_visit(raw, "no readable text extracted")

    compiled = _compile_terms(_goal_terms(goal))
    evidence, _matched_count, matched_terms, chosen = _select_evidence(
        paragraphs, compiled, budget
    )
    if not evidence:
        return _empty_visit(raw, "no readable text extracted")
    summary = _collapse(evidence)[:400].rstrip()
    return {
        "ok": True,
        "url": raw,
        "title": _collapse(title),
        "fetched_at": _now(),
        "rational": _rational(matched_terms, chosen),
        "evidence": evidence,
        "summary": summary,
        "error": None,
    }


# ---------------------------------------------------------------- combined


def _snippet_result(row: Dict[str, Any], fetched_at: str) -> Dict[str, Any]:
    abstract = str(row.get("abstract") or "")
    return {
        "ok": True,
        "url": str(row.get("url") or ""),
        "title": str(row.get("title") or ""),
        "fetched_at": fetched_at,
        "rational": SNIPPET_RATIONAL,
        "evidence": abstract,
        "summary": _collapse(abstract)[:400],
        "error": None,
    }


def _attach_search_meta(result: Dict[str, Any], row: Dict[str, Any]) -> Dict[str, Any]:
    """Add the search record's bibliographic fields to a visit-style result.

    These are extras on top of the documented visit keys; ``research_api`` uses
    them for citations (``source`` is the provider, e.g. ``europepmc``).
    """
    for key in ("source", "doi", "year", "journal"):
        value = row.get(key)
        if value not in (None, ""):
            result[key] = value
    return result


def search_and_visit(query: str, goal: str, top_k: int = 3) -> Dict[str, Any]:
    """Search, then visit the first ``PVDB_WEB_MAX_VISITS`` results.

    Remaining results are returned from their search abstracts
    (``rational="search snippet only"``).  Returns ``{"enabled", "query",
    "goal", "results", "note"}``; ``enabled`` is false when the module is
    disabled or nothing was found.  Each result is a ``visit()`` dict, plus
    ``source`` / ``doi`` / ``year`` / ``journal`` from the search record when
    known (for citations).
    """
    q = _collapse(query)
    g = str(goal or "").strip()
    base = {"enabled": False, "query": q, "goal": g, "results": [], "note": ""}
    if not _enabled():
        base["note"] = "web evidence disabled (PVDB_WEB_EVIDENCE=0); no network calls made"
        return base
    if not q:
        base["note"] = "empty query"
        return base

    rows = search(q, top_k)
    if not rows:
        base["note"] = (
            "no results from %s (network error or zero hits); see status() for providers"
            % _provider_name()
        )
        return base

    visit_budget = min(len(rows), _max_visits())
    fetched_at = _now()
    results: List[Dict[str, Any]] = []
    visited = 0
    snippets = 0
    for index, row in enumerate(rows):
        if index < visit_budget:
            result = visit(str(row.get("url") or ""), g or q)
            if result.get("ok"):
                visited += 1
            elif row.get("abstract"):
                failure = str(result.get("error") or "unknown error")[:120]
                result = _snippet_result(row, fetched_at)
                result["rational"] = "%s; page visit failed: %s" % (SNIPPET_RATIONAL, failure)
                snippets += 1
        else:
            result = _snippet_result(row, fetched_at)
            snippets += 1
        if not result.get("title") and row.get("title"):
            result["title"] = str(row["title"])
        results.append(_attach_search_meta(result, row))

    base.update(
        {
            "enabled": True,
            "results": results,
            "note": (
                "provider=%s; visited %d page(s); %d result(s) from search snippets; "
                "extraction is deterministic term matching (no LLM)"
                % (_provider_name(), visited, snippets)
            ),
        }
    )
    return base
