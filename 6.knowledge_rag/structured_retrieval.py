# -*- coding: utf-8 -*-
"""Deterministic, offline-testable retrieval helpers for the RAG API.

Everything here is pure Python 3.8 + stdlib.  The API wires these helpers
around the existing hybrid/multiaspect retriever (which is intentionally left
untouched) as a safety net for failure modes observed on the 594-question
paired eval:

* CountryRegs questions mention a country / notification number (e.g.
  ``G/SPS/N/ALB/209``) while the embedder + RRF return several same-topic
  notifications from other countries -> deterministic title hints reorder the
  already-retrieved pool so the explicitly named notice is cited first.
* CountryRegs documents have no intra-document section headings and are
  excluded from hybrid's structured expansion; appending the best BM25-matching
  unselected passage of the same document gives the generator the missing
  detail without changing top-k or re-indexing anything.
* DPV/ICTV entries have dozens of sections; when the hit section is not the
  one the question asks about, the best matching unselected section from the
  same document is appended (only if it is not already in the context).
* Near-duplicate CountryRegs files (same title, >95% token overlap) are
  dropped from the context so two copies cannot crowd out distinct notices.
* `bare_stats_is_content_query` stops the meta shortcut from swallowing
  taxonomic content questions ("...family X... how many species does it
  include?").
"""

import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

# ---------------------------------------------------------------------------
# Text normalisation
# ---------------------------------------------------------------------------

_WS_RE = re.compile(r"\s+")
_PUNCT_RE = re.compile(r"[^a-z0-9]+")
_TOKEN_RE = re.compile(r"[a-z0-9]{2,}")
_NON_WORD_RE = re.compile(r"[^a-z0-9 ]+")

_FALLBACK_STOPWORDS = set("""
a an and are as at be been being but by can could did do does doing for from
had has have having he her here hers him his how i if in into is it its itself
just me more most my no nor not of on or our ours out over own she should so
some such than that the their theirs them then there these they this those
through to too under until up very was we were what when where which while
who whom why will with would you your yours about after again against all
also any because before below between both during each few further having
itself once only other same s t don now get got give given
""".split())


def normalize_text(text: Any) -> str:
    """Lower-case, collapse whitespace and strip punctuation noise."""
    s = str(text or "").lower()
    s = _WS_RE.sub(" ", s)
    return s.strip()


def clean_section_label(label: Any) -> str:
    """Display-safe section label stripped of markdown emphasis/markers."""
    s = str(label or "")
    s = s.replace("**", "").replace("__", "").replace("`", "")
    s = s.replace("*", "").replace("_", " ")
    s = _WS_RE.sub(" ", s).strip()
    return s.strip("#:; ").strip()


def _norm_tokens(text: Any) -> Set[str]:
    return set(w for w in _TOKEN_RE.findall(str(text or "").lower())
               if w not in _FALLBACK_STOPWORDS)


def _fallback_tokens(text: Any) -> List[str]:
    return [w for w in _TOKEN_RE.findall(str(text or "").lower())
            if w not in _FALLBACK_STOPWORDS]


# ---------------------------------------------------------------------------
# SPS notification numbers / document kinds
# ---------------------------------------------------------------------------
# Accepts "G/SPS/N/ALB/209", "G SPS N ALB 209 Add.1" (retriever's tidied
# title), and optional /Rev.2 /Add.1 /Corr.1 suffixes.
_DOC_RE = re.compile(
    r"G\s*[\/ ]?\s*SPS\s*[\/ ]?\s*N\s*[\/ ]?\s*([A-Za-z]{2,4})"
    r"\s*[\/ ]?\s*(\d{1,5})"
    r"(?:\s*[\/ ]?\s*(Add|Rev|Corr)\.?\s*(\d+))?",
    re.IGNORECASE,
)

_DOC_KIND_PATTERNS = (
    ("add", re.compile(r"\baddend(?:um|a)\b|\badd\.?\s*\d+\b", re.IGNORECASE)),
    ("corr", re.compile(r"\bcorrigend(?:um|a)\b|\bcorr\.?\s*\d+\b", re.IGNORECASE)),
    ("rev", re.compile(r"\brev(?:ision|ised|ised|\.)?\b|\brev\.?\s*\d+\b", re.IGNORECASE)),
    ("emergency", re.compile(r"\bemergency\b", re.IGNORECASE)),
    ("draft", re.compile(r"\bdraft\b", re.IGNORECASE)),
)


def parse_sps_doc_numbers(text: Any) -> List[Tuple[str, str]]:
    """Return unique ``(base, full)`` canonical SPS numbers found in *text*."""
    raw = str(text or "")
    seen = set()
    out: List[Tuple[str, str]] = []
    for m in _DOC_RE.finditer(raw):
        cc = m.group(1).upper()
        num = m.group(2)
        base = "G/SPS/N/%s/%s" % (cc, num)
        full = base
        if m.group(3):
            full = "%s/%s.%s" % (base, m.group(3).capitalize(), m.group(4))
        if full in seen:
            continue
        seen.add(full)
        out.append((base, full))
    return out


def sps_doc_number(text: Any) -> str:
    """First canonical SPS notification number in *text*, or ``""``."""
    nums = parse_sps_doc_numbers(text)
    return nums[0][1] if nums else ""


def _doc_matches(query_bases: Sequence[str], query_fulls: Sequence[str],
                 result_text: str) -> Tuple[float, int]:
    """Return (match_score, matched_suffix_count) for result doc numbers."""
    parsed = parse_sps_doc_numbers(result_text)
    if not parsed:
        return 0.0, 0
    best = 0.0
    base_hits = 0
    for base, full in parsed:
        if base in query_bases:
            base_hits += 1
        if full in query_fulls:
            best = max(best, 1.0)
        elif base in query_bases:
            # Query names a base, result is an addendum/correction, or vice versa.
            q_suffix = any(qf.startswith(base + "/") for qf in query_fulls)
            r_suffix = ("/" in full[len(base):])
            if q_suffix and not r_suffix:
                best = max(best, 0.45)
            else:
                best = max(best, 0.8)
    return best, base_hits


# ---------------------------------------------------------------------------
# Country aliases / titles
# ---------------------------------------------------------------------------
# Normalised names belonging to the same country (spelling / official-name
# variants used across the mirrored corpus and eval questions).
_COUNTRY_SYNONYM_GROUPS = (
    {"united states of america", "united states", "usa", "u s a"},
    {"united kingdom", "uk", "britain", "great britain", "united kingdom of great britain and northern ireland"},
    {"russian federation", "russia"},
    {"republic of korea", "korea", "south korea", "republic of korea south"},
    {"taiwan china", "taiwan", "chinese taipei"},
    {"viet nam", "vietnam"},
    {"czechia", "czech republic"},
    {"turkey", "turkiye", "turkey turkiye"},
    {"european union", "eu"},
    {"lao peoples democratic republic", "lao pdr", "laos", "lao people s democratic republic"},
    {"macao china", "macao", "macau", "macao special administrative region"},
    {"china", "peoples republic of china", "prc"},
    {"hong kong china", "hong kong"},
    {"bolivia plurinational state of", "bolivia"},
    {"tanzania united republic of", "tanzania"},
    {"iran islamic republic of", "iran"},
    {"syrian arab republic", "syria"},
    {"brunei darussalam", "brunei"},
    {"moldova republic of", "moldova"},
    {"venezuela bolivarian republic of", "venezuela"},
    {"cote d ivoire", "ivory coast"},
    {"congo democratic republic of the", "democratic republic of the congo", "drc"},
    {"palestine state of", "palestine"},
    {"myanmar", "burma"},
    {"north macedonia", "macedonia"},
    {"eswatini", "swaziland"},
)

_DEMONYM_TO_COUNTRY = {
    "albanian": "Albania",
    "american": "United States of America",
    "argentine": "Argentina",
    "argentinian": "Argentina",
    "australian": "Australia",
    "austrian": "Austria",
    "bangladeshi": "Bangladesh",
    "belgian": "Belgium",
    "bolivian": "Bolivia",
    "brazilian": "Brazil",
    "british": "United Kingdom",
    "bulgarian": "Bulgaria",
    "burmese": "Myanmar",
    "burundian": "Burundi",
    "cambodian": "Cambodia",
    "canadian": "Canada",
    "chilean": "Chile",
    "chinese": "China",
    "colombian": "Colombia",
    "costa rican": "Costa Rica",
    "croatian": "Croatia",
    "cuban": "Cuba",
    "cypriot": "Cyprus",
    "czech": "Czechia",
    "danish": "Denmark",
    "dominican": "Dominican Republic",
    "dutch": "Netherlands",
    "ecuadorian": "Ecuador",
    "egyptian": "Egypt",
    "emirati": "United Arab Emirates",
    "estonian": "Estonia",
    "ethiopian": "Ethiopia",
    "filipino": "Philippines",
    "finnish": "Finland",
    "french": "France",
    "georgian": "Georgia",
    "german": "Germany",
    "ghanaian": "Ghana",
    "greek": "Greece",
    "guatemalan": "Guatemala",
    "haitian": "Haiti",
    "honduran": "Honduras",
    "hungarian": "Hungary",
    "indian": "India",
    "indonesian": "Indonesia",
    "iranian": "Iran",
    "iraqi": "Iraq",
    "irish": "Ireland",
    "israeli": "Israel",
    "italian": "Italy",
    "ivorian": "Cote d'Ivoire",
    "jamaican": "Jamaica",
    "japanese": "Japan",
    "jordanian": "Jordan",
    "kazakh": "Kazakhstan",
    "kenyan": "Kenya",
    "korean": "Republic of Korea",
    "kuwaiti": "Kuwait",
    "laotian": "Lao People's Democratic Republic",
    "latvian": "Latvia",
    "lebanese": "Lebanon",
    "libyan": "Libya",
    "lithuanian": "Lithuania",
    "luxembourgish": "Luxembourg",
    "malagasy": "Madagascar",
    "malaysian": "Malaysia",
    "malawian": "Malawi",
    "malian": "Mali",
    "mauritian": "Mauritius",
    "mexican": "Mexico",
    "moldovan": "Moldova",
    "mongolian": "Mongolia",
    "moroccan": "Morocco",
    "mozambican": "Mozambique",
    "namibian": "Namibia",
    "nepalese": "Nepal",
    "nepali": "Nepal",
    "new zealander": "New Zealand",
    "nicaraguan": "Nicaragua",
    "nigerian": "Nigeria",
    "norwegian": "Norway",
    "omani": "Oman",
    "pakistani": "Pakistan",
    "panamanian": "Panama",
    "paraguayan": "Paraguay",
    "peruvian": "Peru",
    "polish": "Poland",
    "portuguese": "Portugal",
    "qatari": "Qatar",
    "romanian": "Romania",
    "russian": "Russian Federation",
    "rwandan": "Rwanda",
    "saudi": "Saudi Arabia",
    "senegalese": "Senegal",
    "serbian": "Serbia",
    "singaporean": "Singapore",
    "slovak": "Slovakia",
    "slovenian": "Slovenia",
    "south african": "South Africa",
    "spanish": "Spain",
    "sri lankan": "Sri Lanka",
    "sudanese": "Sudan",
    "swedish": "Sweden",
    "swiss": "Switzerland",
    "syrian": "Syrian Arab Republic",
    "taiwanese": "Taiwan, China",
    "tanzanian": "Tanzania",
    "thai": "Thailand",
    "tunisian": "Tunisia",
    "turkish": "Turkey",
    "ugandan": "Uganda",
    "ukrainian": "Ukraine",
    "uruguayan": "Uruguay",
    "venezuelan": "Venezuela",
    "vietnamese": "Viet Nam",
    "yemeni": "Yemen",
    "zambian": "Zambia",
    "zimbabwean": "Zimbabwe",
}


def _country_key(name: Any) -> str:
    """Normalised key used to compare country names across sources."""
    norm = _PUNCT_RE.sub(" ", str(name or "").lower())
    norm = _WS_RE.sub(" ", norm).strip()
    if norm.startswith("the "):
        norm = norm[4:]
    # Drop trailing apostrophe-s artifacts ("people s" vs "peoples").
    norm = norm.replace("people s ", "peoples ")
    for group in _COUNTRY_SYNONYM_GROUPS:
        if norm in group:
            # Deterministic representative: the lexicographically first member.
            return sorted(group)[0]
    return norm


def country_from_title(title: Any) -> str:
    """Extract the country prefix from a CountryRegs doc title.

    Handles the corpus builder format (``Albania — G/SPS/N/ALB/209``) and the
    retriever's title form after underscores were replaced by spaces
    (``Albania  G SPS N ALB 209``).
    """
    t = str(title or "").strip()
    if not t:
        return ""
    for sep in (" — ", " – ", " - "):
        if sep in t:
            return t.split(sep, 1)[0].strip(" ,;:-")
    if "  " in t:
        return t.split("  ", 1)[0].strip(" ,;:-")
    m = re.search(r"\s+G\s*[\/ ]?\s*SPS\b", t, re.IGNORECASE)
    if m:
        return t[:m.start()].strip(" ,;:-")
    return ""


def _country_aliases(country_names: Optional[Iterable[str]] = None) -> Dict[str, str]:
    """Map normalised alias -> canonical display name.

    Known corpus country names take precedence, so ``taiwan`` maps to the
    exact prefix used in titles (``Taiwan, China``).  If no list is supplied,
    the built-in synonym/demonym tables still work.
    """
    aliases: Dict[str, str] = {}
    known = [str(c).strip() for c in (country_names or []) if str(c).strip()]
    by_group: Dict[str, str] = {}
    for c in sorted(known):
        key = _country_key(c)
        if key and key not in by_group:
            by_group[key] = c
        aliases.setdefault(_country_key(c), c)
        # Also register the plain normalised spelling (without group rewrite)
        plain = _WS_RE.sub(" ", _PUNCT_RE.sub(" ", c.lower())).strip()
        if plain:
            aliases[plain] = c
    for group in _COUNTRY_SYNONYM_GROUPS:
        for member in group:
            gkey = _country_key(member)
            if gkey in by_group:
                aliases[member] = by_group[gkey]
            else:
                aliases.setdefault(member, member.title())
    for demonym, canonical in _DEMONYM_TO_COUNTRY.items():
        gkey = _country_key(canonical)
        aliases[demonym] = by_group.get(gkey, canonical)
    return aliases


def known_countries_from_kb(kb: Any) -> List[str]:
    """Cached list of CountryRegs title prefixes present in *kb*."""
    if kb is None:
        return []
    cached = getattr(kb, "_structured_country_vocab", None)
    if cached is not None:
        return cached
    names: List[str] = []
    seen: Set[str] = set()
    for doc in getattr(kb, "_docs", None) or []:
        if doc.get("source") != "CountryRegs":
            continue
        name = country_from_title(doc.get("title"))
        if not name:
            continue
        key = _country_key(name)
        if key and key not in seen:
            seen.add(key)
            names.append(name)
    try:
        setattr(kb, "_structured_country_vocab", names)
    except Exception:
        pass
    return names


# ---------------------------------------------------------------------------
# Query hints
# ---------------------------------------------------------------------------

_HAS_PHRASE_CACHE: Dict[str, "re.Pattern"] = {}


def _phrase_re(alias: str) -> "re.Pattern":
    pat = _HAS_PHRASE_CACHE.get(alias)
    if pat is None:
        pat = re.compile(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])")
        _HAS_PHRASE_CACHE[alias] = pat
    return pat


def parse_query_hints(query: Any, country_names: Optional[Iterable[str]] = None) -> Dict[str, Any]:
    """Deterministic query hints (no KB / no network needed)."""
    q = str(query or "").strip()
    doc_numbers: List[str] = []
    doc_bases: List[str] = []
    for base, full in parse_sps_doc_numbers(q):
        if full not in doc_numbers:
            doc_numbers.append(full)
        if base not in doc_bases:
            doc_bases.append(base)

    years = sorted(set(re.findall(r"\b(?:19|20)\d{2}\b", q)))

    doc_kinds = []
    for name, pat in _DOC_KIND_PATTERNS:
        if pat.search(q) and name not in doc_kinds:
            doc_kinds.append(name)

    q_norm = _PUNCT_RE.sub(" ", q.lower())
    q_norm = _WS_RE.sub(" ", q_norm).strip()
    alias_map = _country_aliases(country_names)
    # Longest aliases first so "south africa" wins over a shorter prefix.
    found_keys: List[str] = []
    found_display: List[str] = []
    for alias in sorted(alias_map, key=len, reverse=True):
        if not alias or len(alias) < 2:
            continue
        if _phrase_re(alias).search(q_norm):
            canonical = alias_map[alias]
            key = _country_key(canonical)
            if key not in found_keys:
                found_keys.append(key)
            if canonical not in found_display:
                found_display.append(canonical)
    return {
        "query": q,
        "doc_numbers": doc_numbers,
        "doc_bases": doc_bases,
        "countries": found_display,
        "country_keys": found_keys,
        "years": years,
        "doc_kinds": doc_kinds,
    }


# ---------------------------------------------------------------------------
# Section-intent mapping (DPV/ICTV section names use aspect words that do not
# always stem to the question wording, e.g. "transmitted" vs "Transmission").
# ---------------------------------------------------------------------------

_INTENT_RULES = (
    ("transmission", re.compile(
        r"\btransmit\w*\b|\bvector\w*\b|\baphids?\b|\bwhitefl\w*\b|\bplanthopper\w*\b|"
        r"\bleafhopper\w*\b|\bthrips\b|\bnematod\w*\b|\bgraft\w*\b|\bdodder\b|"
        r"\bseed[- ]born\w*\b|传播|介体|媒介|蚜虫|飞虱|叶蝉|粉虱|蓟马|线虫|嫁接|种子传播",
        re.IGNORECASE)),
    ("symptoms", re.compile(
        r"\bsymptom\w*\b|\bletions?\b|\bnecros[ie]s\b|\bmosaic\b|\bstunt\w*\b|"
        r"\byellow\w*\b|\bchloros[ie]s\b|\bvein\b|症状|病斑|花叶|黄化",
        re.IGNORECASE)),
    ("host", re.compile(
        r"\bhost range\b|\bhosts?\b|\bsusceptible\b|\binfect(?:s|ed|ion|ing)?\b|"
        r"\bpropagat\w*\b|\bassay host\b|寄主|宿主",
        re.IGNORECASE)),
    ("taxonomy", re.compile(
        r"\btaxonom\w*\b|\bfamil(?:y|ies)\b|\bgenus\b|\bgenera\b|\bspecies\b|"
        r"\bestablish\w*\b|\bclassif\w*\b|\brealm\b|\border\b|分类|科|属|种",
        re.IGNORECASE)),
    ("genome", re.compile(
        r"\bgenome\b|\breplicat\w*\b|\bmolecular\b|\bsequenc\w*\b|\bsegment\w*\b|"
        r"\born\b|\bopen reading frame\b|基因组|复制|序列|片段",
        re.IGNORECASE)),
    ("particle", re.compile(
        r"\bparticles?\b|\bvirions?\b|\bcapsids?\b|\bstructure\b|\bproteins?\b|"
        r"\bplddt\b|\bcoat\b|衣壳|颗粒|结构|蛋白",
        re.IGNORECASE)),
    ("serology", re.compile(
        r"\bserolog\w*\b|\bantigen\w*\b|血清学|抗原", re.IGNORECASE)),
    ("stability", re.compile(
        r"\bstabilit\w*\b|\bthermal\b|\binactivation\b|\bsap\b|稳定性|致死温度",
        re.IGNORECASE)),
    ("purification", re.compile(
        r"\bpurif\w*\b|纯化", re.IGNORECASE)),
    ("ecology", re.compile(
        r"\becolog\w*\b|\bcontrol\b|\bmanagement\b|\bepidemiolog\w*\b|"
        r"\beconomic\b|防治|防控|流行", re.IGNORECASE)),
    ("distribution", re.compile(
        r"\bgeograph\w*\b|\bdistribut\w*\b|\boccur\w*\b|\bcountr(?:y|ies)\b|"
        r"\bregion\w*\b|地理分布|分布|国家|地区", re.IGNORECASE)),
    ("relationships", re.compile(
        r"\brelationships?\b|\baffinit\w*\b|\bcompar\w*\b|关系|亲缘", re.IGNORECASE)),
    ("detection", re.compile(
        r"\bdetect\w*\b|\bdiagnos\w*\b|\bassay\b|\bpcr\b|\bprimer\w*\b|"
        r"检测|诊断|扩增", re.IGNORECASE)),
    ("notes", re.compile(r"\bnotes?\b", re.IGNORECASE)),
)

_SECTION_KEYWORDS = {
    "transmission": ("transmission", "transmitted", "vector", "insect", "seed", "graft", "dodder", "pollinat"),
    "symptoms": ("symptom", "host range", "symptomatology", "disease", "lesion", "necro"),
    "host": ("host range", "host", "symptom", "symptomatology", "suscept"),
    "taxonomy": ("taxonomy", "summary", "family:", "genus:", "species:", "distinguishing",
                 "classification", "relationships", "establish", "nomenclature"),
    "genome": ("genome", "replication", "organization", "organisation", "nucleic acid",
               "molecular", "translation", "expression"),
    "particle": ("particle", "virion", "structure", "composition", "capsid", "protein", "properties"),
    "serology": ("serolog", "antigen", "antibod"),
    "stability": ("stability", "sap", "thermal", "inactivation", "properties of"),
    "purification": ("purif",),
    "ecology": ("ecology", "control", "management", "epidemiolog", "disease", "control"),
    "distribution": ("distribution", "geograph", "occurrence", "range", "host range"),
    "relationships": ("relationship", "affinit", "related", "distinguishing", "compar"),
    "detection": ("detect", "diagnos", "assay", "serolog", "hybridization", "indexing"),
    "notes": ("note",),
}


def section_intent_tags(query: Any) -> Set[str]:
    """Map question wording to canonical section-intent tags."""
    q = str(query or "")
    tags: Set[str] = set()
    for tag, pat in _INTENT_RULES:
        if pat.search(q):
            tags.add(tag)
    return tags


def section_matches_intent(section: Any, tags: Iterable[str]) -> bool:
    """True when a section label matches any requested intent tag."""
    label = clean_section_label(section).lower()
    if not label:
        return False
    for tag in tags or ():
        for kw in _SECTION_KEYWORDS.get(tag, ()):
            if kw in label:
                return True
    return False


# ---------------------------------------------------------------------------
# BM25 scoring + section selection helpers
# ---------------------------------------------------------------------------

def bm25_score(tokens: Iterable[str], tf: Any, dl: float, idf: Dict[str, float],
               avgdl: float, k1: float = 1.5, b: float = 0.75) -> float:
    """Standard Okapi BM25 score for *tokens* against one passage's tf/dl."""
    if not tokens:
        return 0.0
    avgdl = avgdl or 1.0
    inv_avg = 1.0 / avgdl
    s = 0.0
    for term in tokens:
        f = tf.get(term) if hasattr(tf, "get") else 0
        if not f:
            continue
        s += idf.get(term, 0.0) * f * (k1 + 1.0) / (
            f + k1 * (1.0 - b + b * dl * inv_avg))
    return s


def _normalized_text(text: Any) -> str:
    return _WS_RE.sub(" ", str(text or "").lower()).strip()


def included_sections(result: Dict[str, Any], max_n: int = 6) -> List[str]:
    """Section labels present in a result (primary section + headings + extras)."""
    out: List[str] = []
    seen: Set[str] = set()

    def _add(label: Any) -> None:
        clean = clean_section_label(label)
        if not clean:
            return
        norm = normalize_text(clean)
        if not norm or norm in seen:
            return
        seen.add(norm)
        out.append(clean)

    _add(result.get("section") or "")
    for s in result.get("supplement_sections") or []:
        _add(s)
    text = result.get("text") or ""
    title_norm = normalize_text(result.get("title") or "")
    for line in text.splitlines():
        m = re.match(r"^\s{0,3}#{1,6}\s+(.+?)\s*$", line)
        if not m:
            continue
        clean = clean_section_label(m.group(1))
        if not clean:
            continue
        norm = normalize_text(clean)
        if norm == title_norm or norm.startswith(("figure ", "table ")):
            continue
        _add(clean)
        if len(out) >= max_n:
            break
    return out[:max_n]


def extra_sections(result: Dict[str, Any], primary_label: Optional[str] = None,
                   max_n: int = 4) -> List[str]:
    """Sections included in the result other than its primary section."""
    primary_keys: Set[str] = set()
    candidates = [result.get("section") or "", primary_label or ""]
    for v in candidates:
        clean = clean_section_label(v)
        norm = normalize_text(clean)
        if norm:
            primary_keys.add(norm)
            if " › " in clean:
                leaf = clean.rsplit(" › ", 1)[-1]
                ln = normalize_text(leaf)
                if ln:
                    primary_keys.add(ln)
    out: List[str] = []
    seen: Set[str] = set()
    labels = list(result.get("supplement_sections") or [])
    labels.extend(included_sections(result, max_n=max(max_n * 2, 8)))
    for s in labels:
        clean = clean_section_label(s)
        norm = normalize_text(clean)
        if not clean or not norm or norm in seen:
            continue
        if norm in primary_keys:
            continue
        seen.add(norm)
        out.append(clean)
        if len(out) >= max_n:
            break
    return out


# ---------------------------------------------------------------------------
# Re-ranking / dedup
# ---------------------------------------------------------------------------

def _result_doc_text(result: Dict[str, Any]) -> str:
    """Title/section plus a short body slice, used only for hint matching."""
    return " ".join([
        str(result.get("title") or ""),
        str(result.get("section") or ""),
        str(result.get("text") or "")[:1200],
    ])


def _result_doc_kind_match(kinds: Sequence[str], result: Dict[str, Any]) -> bool:
    if not kinds:
        return False
    title = str(result.get("title") or "").lower()
    section = str(result.get("section") or "").lower()
    text_head = str(result.get("text") or "")[:600].lower()
    hay = title + " " + section + " " + text_head
    for kind in kinds:
        if kind == "add":
            if ("addendum" in title or re.search(r"\badd\.?\s*\d", title)
                    or "addendum" in hay or re.search(r"\badd\.?\s*\d", hay)):
                return True
        elif kind == "corr":
            if "corr" in title or "corrigend" in hay:
                return True
        elif kind == "rev":
            if re.search(r"\brev\.?\s*\d", title) or "revision" in hay:
                return True
        elif kind == "emergency":
            if "emergency" in hay:
                return True
        elif kind == "draft":
            if "draft" in hay:
                return True
    return False


def rerank_results(query: Any, results: List[Dict[str, Any]],
                   country_names: Optional[Iterable[str]] = None,
                   hints: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Stable re-rank by deterministic query hints (no documents dropped).

    Only boosts results already retrieved; the base order is preserved for
    queries that carry no country/doc-number/type/year hint.
    """
    if not results:
        return list(results or [])
    hints = hints if hints is not None else parse_query_hints(query, country_names)
    if not hints:
        return list(results)
    doc_fulls = list(hints.get("doc_numbers") or [])
    doc_bases = list(hints.get("doc_bases") or [])
    country_keys = set(hints.get("country_keys") or [])
    years = list(hints.get("years") or [])
    kinds = list(hints.get("doc_kinds") or [])
    if not (doc_fulls or country_keys or years or kinds):
        return list(results)

    scored: List[Tuple[float, int, Dict[str, Any]]] = []
    for rank, r in enumerate(results):
        base = 1.0 / (3.0 + rank)
        boost = 0.0
        source = r.get("source") or ""
        doc_score = 0.0
        if doc_bases or doc_fulls:
            title = str(r.get("title") or "")
            doc_score, _hits = _doc_matches(doc_bases, doc_fulls, title)
            if doc_score <= 0:
                # Titles occasionally omit the number while section/body has it.
                doc_score, _hits = _doc_matches(doc_bases, doc_fulls,
                                                " ".join([title, str(r.get("section") or "")]))
            boost += 0.60 * doc_score
        if country_keys and source == "CountryRegs":
            rcountry = country_from_title(r.get("title") or "")
            if rcountry and _country_key(rcountry) in country_keys:
                boost += 0.25
        if kinds and _result_doc_kind_match(kinds, r):
            boost += 0.30 if doc_score > 0 else 0.06
        if years:
            hay = _result_doc_text(r)
            if any(y in hay for y in years):
                boost += 0.02
        scored.append((base + boost, rank, r))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [item[2] for item in scored]


def _jaccard(a: Set[str], b: Set[str]) -> float:
    if not a or not b:
        return 0.0
    union = len(a | b)
    return len(a & b) / float(union) if union else 0.0


def dedupe_results(results: List[Dict[str, Any]],
                   near_threshold: float = 0.95) -> List[Dict[str, Any]]:
    """Drop exact duplicates and near-identical same-title notifications."""
    out: List[Dict[str, Any]] = []
    seen_texts: Set[str] = set()
    title_tokens: List[Tuple[str, str, Set[str]]] = []
    for r in results or []:
        text_norm = _normalized_text(r.get("text") or "")
        if text_norm and text_norm in seen_texts:
            continue
        source = str(r.get("source") or "")
        title_norm = normalize_text(r.get("title") or "")
        tokens: Optional[Set[str]] = None
        if near_threshold and near_threshold < 1.0 and title_norm and len(text_norm) >= 200:
            tokens = set(re.findall(r"[a-z0-9]{3,}", text_norm))
            dup = False
            if len(tokens) >= 20:
                for s2, t2, toks2 in title_tokens:
                    if s2 == source and t2 == title_norm and len(toks2) >= 20:
                        if _jaccard(tokens, toks2) >= near_threshold:
                            dup = True
                            break
            if dup:
                continue
            title_tokens.append((source, title_norm, tokens))
        if text_norm:
            seen_texts.add(text_norm)
        out.append(r)
    return out


# ---------------------------------------------------------------------------
# CountryRegs / DPV / ICTV supplementary section selection
# ---------------------------------------------------------------------------

def _select_best_passage(query_tokens: Set[str], intent_tags: Set[str],
                         doc_id: Any, kb: Any, used_pids: Set[Any],
                         context_norms: Sequence[str],
                         tokenize: Any) -> Optional[Tuple[float, int, Dict[str, Any]]]:
    """Pick the best unselected passage of *doc_id* by BM25 (+intent/header)."""
    order_map = getattr(kb, "_doc_passage_idx", None) or {}
    order = order_map.get(doc_id)
    if not order:
        return None
    passages = getattr(kb, "_passages", None) or []
    tf_list = getattr(kb, "_tf", None) or []
    dl_list = getattr(kb, "_dl", None) or []
    idf = getattr(kb, "_idf", None) or {}
    avgdl = getattr(kb, "_avgdl", 1.0) or 1.0
    best: Optional[Tuple[float, int, Dict[str, Any]]] = None
    best_rank = -1
    for seq_idx, pid in enumerate(order):
        if pid in used_pids:
            continue
        if pid >= len(passages) or pid >= len(tf_list) or pid >= len(dl_list):
            continue
        p = passages[pid]
        text_norm = _normalized_text(p.get("text") or "")
        if not text_norm:
            continue
        if any(text_norm in cn for cn in context_norms):
            continue
        bm25_s = bm25_score(query_tokens, tf_list[pid], dl_list[pid], idf, avgdl)
        section = p.get("section") or ""
        tag_hit = section_matches_intent(section, intent_tags)
        label_hits = 0
        if section:
            label_hits = len(query_tokens & set(tokenize(section)))
        score = bm25_s + (2.0 if tag_hit else 0.0) + min(2.0, float(label_hits))
        if score <= 0.0:
            continue
        if best is None or score > best[0] or (score == best[0] and seq_idx < best_rank):
            best = (score, seq_idx, p)
            best_rank = seq_idx
    return best


def _primary_section_match(result: Dict[str, Any], tags: Set[str]) -> bool:
    if not tags:
        return False
    if section_matches_intent(result.get("section") or "", tags):
        return True
    for s in included_sections(result, max_n=4):
        if section_matches_intent(s, tags):
            return True
    return False


def enhance_results(query: Any, results: List[Dict[str, Any]], kb: Any = None,
                    base_chars: int = 1600, extra_chars: int = 700,
                    max_extra: int = 3,
                    country_names: Optional[Iterable[str]] = None,
                    tokenize: Any = None, dedupe_near: bool = True,
                    near_threshold: float = 0.95,
                    expand_country: bool = True, expand_struct: bool = True) -> List[Dict[str, Any]]:
    """Context-assembly enhancement applied to retrieved results.

    Returns a new list of shallow-copied result dicts.  Any failure is left to
    the caller's try/except (the caller falls back to the original list).
    """
    if not results:
        return []
    work = [dict(r) for r in results]
    if kb is None:
        return work
    if tokenize is None:
        try:
            from retriever import _tokens as tokenize  # type: ignore
        except Exception:
            tokenize = _fallback_tokens
    if country_names is None:
        country_names = known_countries_from_kb(kb)

    # 1) deterministic hint re-rank (country / notification number / type / year)
    hints = parse_query_hints(query, country_names)
    work = rerank_results(query, work, country_names=country_names, hints=hints)

    # 2) conservative near-duplicate removal
    if dedupe_near:
        work = dedupe_results(work, near_threshold=near_threshold)

    # 3) append best unselected section / passage from the same document
    if max_extra <= 0 or extra_chars <= 0 or not (expand_country or expand_struct):
        return work
    passages = getattr(kb, "_passages", None)
    if not passages:
        return work
    try:
        q_tokens = set(tokenize(query))
    except Exception:
        return work
    if not q_tokens:
        return work
    idf_map = getattr(kb, "_idf", {}) or {}
    prefix6 = getattr(kb, "_prefix6", {}) or {}
    for t in list(q_tokens):
        if t not in idf_map and len(t) >= 6:
            cand = prefix6.get(t[:6])
            if cand:
                q_tokens.add(cand)
    intent_tags = section_intent_tags(query)

    used_pids = set(r.get("pid") for r in work if r.get("pid") is not None)
    context_norms = [_normalized_text(r.get("text") or "") for r in work]
    context_norms = [x for x in context_norms if x]
    extra_used = 0
    base_chars = max(200, int(base_chars or 1600))
    extra_chars = max(0, int(extra_chars or 0))

    for r in work:
        if extra_used >= max_extra:
            break
        source = r.get("source") or ""
        is_country = source == "CountryRegs"
        is_struct = source in ("DPV", "ICTV")
        if is_country and not expand_country:
            continue
        if is_struct and not expand_struct:
            continue
        if not (is_country or is_struct):
            continue
        doc_id = r.get("doc_id")
        if doc_id is None:
            continue
        pick = _select_best_passage(q_tokens, intent_tags, doc_id, kb,
                                    used_pids, context_norms, tokenize)
        if pick is None:
            continue
        _score, _seq_idx, cand = pick
        # Reject intent-only matches for CountryRegs (all its passages share the
        # same section label, so an intent bonus cannot discriminate).
        cand_section = clean_section_label(cand.get("section") or "")
        cand_text = cand.get("text") or ""
        if is_country:
            # require at least one real query-token hit in this passage
            cand_tokens = set(tokenize(cand_text))
            if not (q_tokens & cand_tokens):
                continue
        else:
            # skip a passage whose section is already represented in context
            existing = set(normalize_text(s) for s in included_sections(r, max_n=8))
            if cand_section and normalize_text(cand_section) in existing:
                continue
        piece = ((("## %s\n" % cand_section) if cand_section and not is_country else "")
                 + cand_text).strip()
        if not piece:
            continue
        if len(piece) > extra_chars:
            piece = piece[:extra_chars].rstrip()
        piece_norm = _normalized_text(piece)
        if not piece_norm:
            continue
        base_text = (r.get("text") or "")[:base_chars]
        if piece_norm in _normalized_text(base_text):
            continue
        # If the base passage's tail was truncated, remember the current text
        # starts from the truncated base so we do not re-include dropped tail.
        new_text = base_text.rstrip() + "\n\n" + piece
        r["text"] = new_text
        r["frag_chars"] = len(new_text)
        r["supplement_text"] = piece
        r["section_supplemented"] = True
        if cand_section and not is_country:
            supp = list(r.get("supplement_sections") or [])
            if all(normalize_text(x) != normalize_text(cand_section) for x in supp):
                supp.append(cand_section)
            r["supplement_sections"] = supp
        used_pids.add(cand.get("pid"))
        context_norms.append(piece_norm)
        extra_used += 1
    return work


# ---------------------------------------------------------------------------
# Meta route guard + citation validation
# ---------------------------------------------------------------------------

_BARE_STATS_EN_RE = re.compile(
    r"\bhow many\s+(?:plant\s+)?(?:viruses|virus species|species|virus records?|"
    r"records?|papers?|documents?|entries)\b",
    re.IGNORECASE,
)
_CORPUS_CONTEXT_RE = re.compile(
    r"(database|corpus|knowledge\s*base|platform|this\s+(?:site|tool|system|assistant)|"
    r"系统|平台|数据库|知识库|语料库)",
    re.IGNORECASE,
)
_TAXON_CONTEXT_RE = re.compile(
    r"\b(?:family|genus|subfamily|order|class|phylum|kingdom|realm)\s+[A-Z][A-Za-z-]+|"
    r"\b(?:does|do|is|are)\s+(?:it|they|this|that)\b[^?]{0,40}\b(?:include|contain|have|comprise)\b|"
    r"\b(?:includes?|contains?|comprises?|infects?|infecting|host range|genome|"
    r"species of)\b",
    re.IGNORECASE,
)


def bare_stats_is_content_query(query: Any) -> bool:
    """True when retriever's bare "how many species/viruses" stats match is
    really a taxonomy/content question (no corpus/system mention)."""
    q = str(query or "")
    if not _BARE_STATS_EN_RE.search(q):
        return False
    if _CORPUS_CONTEXT_RE.search(q):
        return False
    return bool(_TAXON_CONTEXT_RE.search(q))


def refine_meta_kind(query: Any, kind: Optional[str]) -> Optional[str]:
    """Refine retriever.classify_meta_query output for the API route."""
    if kind == "stats" and bare_stats_is_content_query(query):
        return None
    return kind


def citation_report(answer: Any, n_fragments: int) -> Dict[str, List[int]]:
    """Sorted cited/invalid [N] markers against the fragment count."""
    cited: Set[int] = set()
    for m in re.finditer(r"\[(\d+)\]", str(answer or "")):
        try:
            cited.add(int(m.group(1)))
        except ValueError:
            continue
    n = int(n_fragments or 0)
    invalid = sorted(x for x in cited if x < 1 or x > n)
    return {"cited": sorted(cited), "invalid": invalid}
