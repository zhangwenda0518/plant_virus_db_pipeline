# -*- coding: utf-8 -*-
"""Extract explicit activity values from the curated evidence sentences.

Scope: a row is emitted only when a sentence pairs a recognised endpoint with a
numeric value.  Concentration endpoints (EC50/EC90/IC50/IC90/ED50/ID50/CC50) are
accepted only with a concentration unit or, when the snippet has been truncated,
as a unit-less value flagged `unit_missing`.  Rate endpoints (inhibition /
protective / curative / inactivating) are accepted only as percentages.
Everything is marked `evidence_class=literature_snippet` and
`verification=unverified` until a curator checks the source paper.

Sentences that carry digits but yield no row are written to
`activity_not_extracted.tsv` with a reason, so the full-text stage knows where to
look: `no_endpoint` (digits are incidental), `unit_only` (concentration quoted
without an activity anchor), `ambiguous` (anchor + value present but the pairing
is not safe), `other` (a different metric: fold change, elimination rate, ...).

Input : data/site/antivirals.json
Output: src/tools/chemistry/data/compound_activity.json
        data/site/compound_activity.json
        src/tools/chemistry/data/compound_activity_review.tsv
        src/tools/chemistry/data/activity_not_extracted.tsv
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
from collections import Counter
from datetime import datetime, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
IN_PATH = os.path.join(ROOT, "data", "site", "antivirals.json")
FULL_INFO = os.path.join(ROOT, "data", "site", "Plant_Virus_Full.Info.tsv")
OUT_DIR = os.path.join(ROOT, "src/tools/chemistry", "data")
OUT_PATH = os.path.join(OUT_DIR, "compound_activity.json")
PUB_PATH = os.path.join(ROOT, "data", "site", "compound_activity.json")
TSV_PATH = os.path.join(OUT_DIR, "compound_activity_review.tsv")
NOT_EXTRACTED_PATH = os.path.join(OUT_DIR, "activity_not_extracted.tsv")

# --------------------------------------------------------------------------- #
# Token definitions
# --------------------------------------------------------------------------- #
MICRO = "[\u03bc\u00b5]"          # Greek mu or micro sign
NUM = r"\d+(?:\.\d+)?"
_LIST_SEP = r"(?:\s*[,\uff0c\u3001&]\s*(?:and\s+|or\s+)?|\s+(?:and|or|\u548c)\s+)"
_NUM_LIST = rf"{NUM}(?:{_LIST_SEP}{NUM})*"
_NUM_SD = rf"{NUM}(?:\s*\u00b1\s*{NUM})?"          # 78.0±3.8
_NUM_SD_LIST = rf"{_NUM_SD}(?:{_LIST_SEP}{_NUM_SD})*"
_MASS = rf"(?:{MICRO}g|ug|mg|ng|pg|g|kg)"
_VOL = r"(?:mL|ml|dL|dl|\u03bcL|\u00b5L|uL|ul|L|l)"
UNIT_CONC = (
    rf"(?:{_MASS}\s*(?:/|\u00b7|per)\s*{_VOL}"       # μg/mL  mg/l  mg per L
    rf"|{_MASS}\s*{_VOL}\s*[-\u2212]?\s*1"            # μg mL-1  mg l-1
    rf"|{_MASS}\s*(?:/|per)\s*kg)"                    # mg/kg
)
UNIT_MOLAR = (
    rf"(?<![A-Za-z])(?:mmol\s*/\s*L|{MICRO}mol\s*/\s*L|umol\s*/\s*L|mol\s*/\s*L"
    rf"|{MICRO}M|uM|nM|mM|pM)(?![A-Za-z])"
)
UNIT = rf"(?:{UNIT_CONC}|{UNIT_MOLAR}|(?<![A-Za-z])ppm(?![A-Za-z])|%)"
UNIT_RE = re.compile(UNIT, re.I)

# EC50 / EC 50 / EC-50 / EC_50 / EC₅₀ / IC90 / CC50 ...
_SUB_DIGITS = str.maketrans("\u2080\u2081\u2082\u2083\u2084\u2085\u2086\u2087\u2088\u2089",
                            "0123456789")
EP = (
    r"(?<![A-Za-z])(?P<ep>"
    r"(?:EC|IC|ED|ID|CC)\s*[-_ ]?\s*(?:50|90|\u2085\u2080|\u2089\u2080)"
    r")"
)

# Endpoint synonyms (Chinese) mapped onto the canonical endpoints.
ZH_ENDPOINT_RE = re.compile(
    r"(?P<ep>半数有效浓度|半数有效剂量|半数抑制浓度|半数致死浓度|半最大效应浓度)"
)

ENDPOINT_NORM = {
    "ec50": "EC50",
    "ec90": "EC90",
    "ic50": "IC50",
    "ic90": "IC90",
    "ed50": "ED50",
    "id50": "ID50",
    "cc50": "CC50",
}
ZH_ENDPOINT_NORM = {
    "半数有效浓度": "EC50",
    "半数有效剂量": "ED50",
    "半数抑制浓度": "IC50",
    "半数致死浓度": "LC50",
    "半最大效应浓度": "EC50",
}

# --------------------------------------------------------------------------- #
# Activity anchors (rate endpoints).  Order matters: specific before generic.
# --------------------------------------------------------------------------- #
ANCHORS = [
    (r"inhibition\s+rates?|inhibitory\s+rates?|\u6291\u5236\u7387", "inhibition"),
    (r"inhibit\w*|\u6291\u5236\u6d3b\u6027|\u6291\u5236", "inhibition"),
    (r"protective?\s+(?:activit\w*|effect\w*|efficac\w*)|protection\s+rate|"
     r"protection|protective|\u4fdd\u62a4\u7387|\u4fdd\u62a4\u6d3b\u6027|\u4fdd\u62a4", "protective"),
    (r"curative\s+(?:activit\w*|effect\w*|efficac\w*)|curative|therapeutic|"
     r"\u6cbb\u7597\u6548\u679c|\u6cbb\u7597", "curative"),
    (r"inactivat\w*|inactive\b|\u949d\u5316\u6d3b\u6027|\u949d\u5316|\u5931\u6d3b", "inactivating"),
    (r"efficac\w*", "unspecified"),
    (r"antiviral\s+activit\w*|anti-[A-Za-z0-9]+\s+activit\w*|activit\w*|\u6d3b\u6027", "unspecified"),
]
ANCHOR_RE = re.compile("|".join(f"(?P<a{i}>{p})" for i, (p, _t) in enumerate(ANCHORS)), re.I)


def _anchor_type(match: re.Match) -> str:
    for i, (_p, t) in enumerate(ANCHORS):
        if match.group(f"a{i}") is not None:
            return t
    return "unspecified"


ACTIVITY_WORDS = {
    "inhibition", "inhibitory", "inhibits", "inhibit", "inhibited", "protection",
    "protective", "curative", "inactivation", "inactivating", "inactivated",
    "activity", "activities", "effect", "effects", "efficacy", "rate", "rates",
}

# --------------------------------------------------------------------------- #
# Regexes: endpoint + value
# --------------------------------------------------------------------------- #
_EP_SEP = r"(?:\s*(?:values?|value|\u503c))?\s*"
# Non-digit gap: the endpoint and its value may be separated by words but never
# by another number (that would belong to a different quantity).
EP_THEN_VALUE = re.compile(
    rf"{EP}{_EP_SEP}(?P<gap>[^\d%]{{0,80}}?)"
    rf"(?P<op>\s*(?:[<>\u2264\u2265~]|up to|about|approximately|approx\.?|~))?\s*"
    rf"(?P<val>{NUM})(?:\s*\u00b1\s*{NUM})?"
    rf"(?:\s*(?:[-\u2013\u2212]|to)\s*(?P<hi>{NUM}))?"
    rf"\s*(?P<unit>{UNIT})?",
    re.I,
)
EP_THEN_VALUE_UNITLESS = re.compile(
    rf"{EP}{_EP_SEP}(?:=|:|\u4e3a|of|is|was|were)?\s*(?P<val>{NUM})"
    rf"(?:\s*\u00b1\s*{NUM})?(?!\s*(?:{UNIT}))",
    re.I,
)
# "EC50 values ... against TMV were ... 69.6" (snippet truncated, value at the end)
EP_TAIL_VALUE = re.compile(
    rf"{EP}.{{0,140}}?\b(?:were|was|is|are)\b[^\d%]{{0,12}}(?P<val>{NUM})",
    re.I,
)
# "18.4 μg/mL (EC50)" / "18.4 μg/mL for IC50"
VALUE_THEN_EP = re.compile(
    rf"(?P<val>{NUM})\s*(?P<unit>{UNIT})\s*(?:\(|,|;|\s)*(?:for\s+)?{EP}",
    re.I,
)
ZH_ENDPOINT_VALUE = re.compile(
    rf"(?P<ep>半数有效浓度|半数有效剂量|半数抑制浓度|半数致死浓度|半最大效应浓度)"
    rf"[^\d%]{{0,20}}(?P<val>{NUM})\s*(?P<unit>{UNIT})?",
    re.I,
)

# --------------------------------------------------------------------------- #
# Regexes: rate endpoints
# --------------------------------------------------------------------------- #
PCT_RE = re.compile(
    rf"(?P<lo>{NUM})\s*[-\u2013\u2212~]\s*(?P<hi>{NUM})\s*[%\uff05]"
    rf"|(?P<chain>{_NUM_SD}\s*[%\uff05](?:{_LIST_SEP}{_NUM_SD}\s*[%\uff05])+)"
    rf"|(?P<vals>{_NUM_SD_LIST})\s*[%\uff05]",
    re.I,
)

TC_RE = re.compile(
    rf"(?:at|in\s+the\s+presence\s+of|concentration\s+of|\u6d53\u5ea6\u4e3a|\u5728)"
    rf"\s*(?:a\s+)?(?:final\s+)?(?:concentration\s+of\s+)?"
    rf"(?P<val>{NUM})\s*(?P<unit>{UNIT})",
    re.I,
)

# Ordered activity labels, e.g. "curative, protective and inactivating activity ...
# were 55.1, 57.2 and 80.3%"
LABEL_RE = re.compile(
    r"(curative|protective|protection|inactivating|inactivation|inactive|"
    r"inhibitory|inhibition)",
    re.I,
)
LABEL_TYPE = {
    "curative": "curative",
    "protective": "protective",
    "protection": "protective",
    "inactivating": "inactivating",
    "inactivation": "inactivating",
    "inactive": "inactivating",
    "inhibitory": "inhibition",
    "inhibition": "inhibition",
}

# --------------------------------------------------------------------------- #
# Normalisation helpers
# --------------------------------------------------------------------------- #
def _norm_endpoint(raw: str) -> str:
    low = raw.lower().replace(" ", "").replace("_", "").replace("-", "")
    low = low.translate(_SUB_DIGITS)
    return ENDPOINT_NORM.get(low, low.upper())


def _norm_unit(raw: str | None) -> str:
    """Collapse µ/μ/u spellings onto one canonical token (Greek mu)."""
    if not raw:
        return ""
    u = raw.strip().replace("\u00b5", "\u03bc")
    if u in {"%", "\uff05"}:
        return "%"
    # drop the "-1" exponent written after the volume ("µg mL-1" == "µg/mL")
    u = re.sub(r"\s*[-\u2212]\s*1\b", "", u)
    u = re.sub(r"\s*(?:/|\u00b7|per)\s*", "/", u, flags=re.I)
    u = re.sub(r"\s+", "", u)
    low = u.lower().replace("\u03bc", "u")
    if low == "ppm":
        return "ppm"
    molar = {"um": "\u03bcM", "nm": "nM", "mm": "mM", "pm": "pM", "m": "M"}
    if low in molar:
        return molar[low]
    mass_map = {"ug": "\u03bcg", "mg": "mg", "g": "g", "kg": "kg", "ng": "ng",
                "pg": "pg", "umol": "\u03bcmol", "mmol": "mmol", "mol": "mol"}
    if "/" in low:
        mass, _, vol = low.partition("/")
        vol = {"l": "L", "ml": "mL", "dl": "dL", "ul": "\u03bcL"}.get(vol, vol)
        return f"{mass_map.get(mass, mass)}/{vol}" if vol else mass_map.get(mass, mass)
    m = re.match(r"^(ng|pg|ug|mg|g|kg)(ml|dl|ul|l)$", low)
    if m:
        return f"{mass_map[m.group(1)]}/{'mL' if m.group(2) in ('ml', 'dl') else 'L'}"
    m = re.match(r"^(ng|pg|ug|mg|g|kg)kg$", low)
    if m:
        return f"{mass_map[m.group(1)]}/kg"
    return u


def _numbers(raw: str) -> list[float]:
    return [float(x) for x in re.findall(r"\d+(?:\.\d+)?", raw)]


def _is_conc_unit(unit: str) -> bool:
    return bool(unit) and unit != "%"


def _test_concentration(sentence: str, value_pos: int) -> str | None:
    """Nearest 'at X unit' before the value, else the first one after it."""
    before = [m for m in TC_RE.finditer(sentence) if m.start() < value_pos]
    if before:
        m = before[-1]
    else:
        m = TC_RE.search(sentence)
    if not m:
        return None
    unit = _norm_unit(m.group("unit"))
    return f"{m.group('val')} {unit}".strip()


def _activity_type_near(sentence: str, start: int, end: int) -> str:
    window = sentence[max(0, start - 60): end + 40]
    for pattern, atype in ANCHORS:
        if re.search(pattern, window, re.I):
            return atype
    return "unspecified"


def _is_product_concentration(sentence: str, end: int) -> bool:
    """'0.5% Lactoferrin' is a dose, not a rate."""
    m = re.match(r"\s+([A-Z][A-Za-z0-9-]{2,})", sentence[end:])
    if not m:
        return False
    return m.group(1).lower() not in ACTIVITY_WORDS


# --------------------------------------------------------------------------- #
# Extraction passes
# --------------------------------------------------------------------------- #
def _pass_endpoint_values(sentence: str, claimed: list[tuple[int, int]]) -> list[dict]:
    hits: list[dict] = []
    for m in EP_THEN_VALUE.finditer(sentence):
        unit = _norm_unit(m.group("unit"))
        gap = m.group("gap") or ""
        if "%" in sentence[m.start():m.end()]:
            continue
        if unit and not _is_conc_unit(unit):
            continue
        if not unit and len(gap) > 40:
            continue
        val = float(m.group("val"))
        lo = hi = None
        qualifier = (m.group("op") or "").strip()
        if m.group("hi"):
            lo, hi, qualifier = val, float(m.group("hi")), "range"
        hits.append(
            {
                "endpoint": _norm_endpoint(m.group("ep")),
                "value": val,
                "unit": unit or "unitless",
                "unit_missing": not unit,
                "value_low": lo,
                "value_high": hi,
                "value_qualifier": qualifier,
                "activity_type": _activity_type_near(sentence, m.start(), m.end()),
                "anchor": sentence[m.start(): m.start("val")].strip(),
                "match_rule": "endpoint_value",
                "_span": (m.start("val"), m.end("val")),
            }
        )
    for m in EP_THEN_VALUE_UNITLESS.finditer(sentence):
        if any(m.start("val") >= a and m.end("val") <= b for a, b in claimed):
            continue
        if any(abs(m.start("val") - h["_span"][0]) < 3 for h in hits):
            continue
        hits.append(
            {
                "endpoint": _norm_endpoint(m.group("ep")),
                "value": float(m.group("val")),
                "unit": "unitless",
                "unit_missing": True,
                "value_low": None,
                "value_high": None,
                "value_qualifier": "",
                "activity_type": _activity_type_near(sentence, m.start(), m.end()),
                "anchor": sentence[m.start(): m.start("val")].strip(),
                "match_rule": "endpoint_value_unitless",
                "_span": (m.start("val"), m.end("val")),
            }
        )
    for m in EP_TAIL_VALUE.finditer(sentence):
        if any(m.start("val") >= a and m.end("val") <= b for a, b in claimed):
            continue
        if any(abs(m.start("val") - h["_span"][0]) < 3 for h in hits):
            continue
        segment = m.group(0)
        if len(re.findall(EP, segment)) > 1:
            continue
        hits.append(
            {
                "endpoint": _norm_endpoint(m.group("ep")),
                "value": float(m.group("val")),
                "unit": "unitless",
                "unit_missing": True,
                "value_low": None,
                "value_high": None,
                "value_qualifier": "",
                "activity_type": _activity_type_near(sentence, m.start(), m.end()),
                "anchor": segment[: segment.rfind(m.group("val"))].strip(),
                "match_rule": "endpoint_tail_value",
                "_span": (m.start("val"), m.end("val")),
            }
        )
    for m in VALUE_THEN_EP.finditer(sentence):
        unit = _norm_unit(m.group("unit"))
        if not _is_conc_unit(unit):
            continue
        if any(m.start("val") >= a and m.end("val") <= b for a, b in claimed):
            continue
        if any(abs(m.start("val") - h["_span"][0]) < 3 for h in hits):
            continue
        hits.append(
            {
                "endpoint": _norm_endpoint(m.group("ep")),
                "value": float(m.group("val")),
                "unit": unit,
                "unit_missing": False,
                "value_low": None,
                "value_high": None,
                "value_qualifier": "",
                "activity_type": _activity_type_near(sentence, m.start(), m.end()),
                "anchor": sentence[m.end("unit"): m.end()].strip(),
                "match_rule": "value_endpoint",
                "_span": (m.start("val"), m.end("val")),
            }
        )
    for m in ZH_ENDPOINT_VALUE.finditer(sentence):
        if any(m.start("val") >= a and m.end("val") <= b for a, b in claimed):
            continue
        unit = _norm_unit(m.group("unit"))
        hits.append(
            {
                "endpoint": ZH_ENDPOINT_NORM.get(m.group("ep"), "EC50"),
                "value": float(m.group("val")),
                "unit": unit or "unitless",
                "unit_missing": not unit,
                "value_low": None,
                "value_high": None,
                "value_qualifier": "",
                "activity_type": _activity_type_near(sentence, m.start(), m.end()),
                "anchor": m.group("ep"),
                "match_rule": "zh_endpoint_value",
                "_span": (m.start("val"), m.end("val")),
            }
        )
    return hits


def _pct_values(m: re.Match) -> tuple[list[float], float | None, float | None, str]:
    """(values, low, high, qualifier) for one PCT_RE match."""
    if m.group("lo"):
        lo, hi = float(m.group("lo")), float(m.group("hi"))
        return [lo], lo, hi, "range"
    raw = m.group("chain") or m.group("vals") or ""
    raw = re.sub(r"\u00b1\s*\d+(?:\.\d+)?", "", raw)  # drop the SD term
    return _numbers(raw), None, None, ""


def _pass_ordered_rates(sentence: str, claimed: list[tuple[int, int]]) -> list[dict]:
    """'curative, protective and inactivating activity ... were 55.1, 57.2, 80.3%'

    Values are paired with the activity labels in the order they are written.
    """
    hits: list[dict] = []
    for m in PCT_RE.finditer(sentence):
        if any(m.start() >= a and m.end() <= b for a, b in claimed):
            continue
        values, lo, hi, qual = _pct_values(m)
        if lo is not None or len(values) < 2:
            continue
        labels = list(LABEL_RE.finditer(sentence[: m.start()]))
        if len(labels) != len(values):
            continue
        if m.start() - labels[0].start() > 140:
            continue
        for label, value in zip(labels, values):
            hits.append(
                {
                    "endpoint": "inhibition_rate",
                    "value": value,
                    "unit": "%",
                    "unit_missing": False,
                    "value_low": None,
                    "value_high": None,
                    "value_qualifier": "",
                    "activity_type": LABEL_TYPE.get(label.group(1).lower(), "unspecified"),
                    "anchor": label.group(1),
                    "match_rule": "ordered_activity_list",
                    "_span": (m.start(), m.end()),
                    "_claimed": (m.start(), m.end()),
                }
            )
    return hits


def _pass_percent_rates(sentence: str, claimed: list[tuple[int, int]]) -> list[dict]:
    hits: list[dict] = []
    consumed: list[tuple[int, int]] = []
    for m in PCT_RE.finditer(sentence):
        if any(m.start() >= a and m.end() <= b for a, b in claimed):
            continue
        if any(m.start() >= a and m.end() <= b for a, b in consumed):
            continue
        if _is_product_concentration(sentence, m.end()):
            continue
        # --- anchor look-up: backward in the same clause, else forward ---
        atype, anchor = None, ""
        window = sentence[max(0, m.start() - 70): m.start()]
        cut = max(window.rfind("."), window.rfind(";"), window.rfind("\u3002"))
        if cut >= 0:
            window = window[cut + 1:]
        cands = list(ANCHOR_RE.finditer(window))
        if cands:
            c = cands[-1]
            gap = window[c.end():]
            if len(gap) <= 46 and not re.search(r"\d", gap):
                atype, anchor = _anchor_type(c), c.group(0)
        if atype is None:
            after = sentence[m.end(): m.end() + 32]
            c = ANCHOR_RE.search(after)
            if c and not re.search(r"\d", after[: c.start()]):
                atype, anchor = _anchor_type(c), c.group(0)
        if atype is None:
            continue

        values, lo, hi, qual = _pct_values(m)
        for value in values:
            hits.append(
                {
                    "endpoint": "inhibition_rate",
                    "value": value,
                    "unit": "%",
                    "unit_missing": False,
                    "value_low": lo,
                    "value_high": hi,
                    "value_qualifier": qual,
                    "activity_type": atype,
                    "anchor": anchor,
                    "match_rule": "percent_activity",
                    "_span": (m.start(), m.end()),
                }
            )
        consumed.append((m.start(), m.end()))
    return hits


def _pass_zh_rates(sentence: str, claimed: list[tuple[int, int]]) -> list[dict]:
    pat = re.compile(
        rf"(?P<anchor>\u6291\u5236\u7387|\u6291\u5236\u6d3b\u6027|\u4fdd\u62a4\u7387|"
        rf"\u4fdd\u62a4\u6d3b\u6027|\u6cbb\u7597\u6548\u679c|\u949d\u5316\u6d3b\u6027)"
        rf"[^\d%]{{0,20}}(?P<vals>{_NUM_LIST})\s*[%\uff05]"
    )
    hits = []
    for m in pat.finditer(sentence):
        anchor_match = ANCHOR_RE.search(m.group("anchor"))
        atype = _anchor_type(anchor_match) if anchor_match else "unspecified"
        for value in _numbers(m.group("vals")):
            hits.append(
                {
                    "endpoint": "inhibition_rate",
                    "value": value,
                    "unit": "%",
                    "unit_missing": False,
                    "value_low": None,
                    "value_high": None,
                    "value_qualifier": "",
                    "activity_type": atype,
                    "anchor": m.group("anchor"),
                    "match_rule": "zh_percent_activity",
                    "_span": (m.start(), m.end()),
                }
            )
    return hits


PAREN_RATE_RE = re.compile(
    rf"\(\s*(?P<vals>{NUM}\s*[%\uff05](?:{_LIST_SEP}{NUM}\s*[%\uff05])*)"
    rf"(?P<tail>[^)]{{0,40}})\)"
)


def _entity_label_before(sentence: str, pos: int) -> str:
    """Last identifier-like token before a parenthesis ('Compound 5', 'NK-007')."""
    head = sentence[max(0, pos - 24): pos].rstrip()
    m = re.search(r"([A-Za-z0-9][A-Za-z0-9\-.]*)$", head)
    return m.group(1) if m else ""


def _shared_list(sentence: str, names: set[str] | None) -> bool:
    """True when several known compounds share one value list (pairing by order)."""
    if not names:
        return False
    low = sentence.lower()
    hits = 0
    for name in names:
        if len(name) < 3:
            continue
        if name in low:
            hits += 1
            if hits >= 2:
                return True
    return False


def _label_matches(label: str, compound: str | None) -> bool:
    if not compound:
        return True
    if not label:
        return False
    norm = re.sub(r"[\s\-_]", "", compound.lower())
    lab = re.sub(r"[\s\-_]", "", label.lower())
    return lab in norm or norm.endswith(lab)


def _pass_paren_rate_lists(
    sentence: str, claimed: list[tuple[int, int]], compound: str | None,
    masked: str | None = None,
) -> tuple[list[dict], list[tuple[int, int]]]:
    """'32 (74.6%, 76.9%, 72.3%, 75.7% at 500 μg/mL)' -> four rate values.

    When one sentence carries several 'label (x%)' groups, only the group whose
    label matches the current compound is used; the others are blocked so the
    generic percentage pass cannot mis-attribute them.
    """
    hits: list[dict] = []
    blocked: list[tuple[int, int]] = []
    probe = masked if masked is not None else sentence
    matches = list(PAREN_RATE_RE.finditer(sentence))
    if not matches:
        return hits, blocked
    sentence_anchor = ANCHOR_RE.search(probe)
    if not sentence_anchor:
        return hits, blocked
    multi_entity = len(matches) > 1
    for m in matches:
        if any(m.start() >= a and m.end() <= b for a, b in claimed):
            continue
        if multi_entity:
            if not _label_matches(_entity_label_before(sentence, m.start()), compound):
                blocked.append((m.start(), m.end()))
                continue
        elif len(_numbers(m.group("vals"))) < 2:
            continue
        near = ANCHOR_RE.search(probe[max(0, m.start() - 80): m.end() + 80])
        atype = _anchor_type(near) if near else "unspecified"
        for value in _numbers(m.group("vals")):
            hits.append(
                {
                    "endpoint": "inhibition_rate",
                    "value": value,
                    "unit": "%",
                    "unit_missing": False,
                    "value_low": None,
                    "value_high": None,
                    "value_qualifier": "",
                    "activity_type": atype,
                    "anchor": sentence_anchor.group(0),
                    "match_rule": "paren_rate_list",
                    "_span": (m.start(), m.end()),
                }
            )
    return hits, blocked


def _mask_compound(sentence: str, compound: str | None) -> str:
    """Blank the compound label so its digits cannot break anchor windows.

    Skipped when the name itself carries the measured value ("0.5% lactoferrin").
    """
    if not compound or len(compound) < 2:
        return sentence
    if "%" in compound or UNIT_RE.search(compound):
        return sentence
    pattern = rf"(?<![A-Za-z0-9]){re.escape(compound)}(?![A-Za-z0-9])"
    return re.sub(pattern, lambda m: " " * len(m.group(0)), sentence, flags=re.I)


def extract(sentence: str, compound: str | None = None,
            names: set[str] | None = None) -> list[dict]:
    """Return one dict per (endpoint, value, unit, activity_type) pair."""
    if not sentence:
        return []
    masked = _mask_compound(sentence, compound)
    claimed: list[tuple[int, int]] = []
    ordered = _pass_ordered_rates(masked, claimed)
    for h in ordered:
        claimed.append(h.pop("_claimed"))
    endpoint_hits = _pass_endpoint_values(masked, claimed)
    claimed.extend(h["_span"] for h in endpoint_hits)
    paren_hits, blocked = _pass_paren_rate_lists(sentence, claimed, compound, masked)
    claimed.extend(h["_span"] for h in paren_hits)
    claimed.extend(blocked)
    rate_hits = _pass_percent_rates(masked, claimed)
    rate_hits += _pass_zh_rates(masked, claimed)
    hits = endpoint_hits + ordered + paren_hits + rate_hits

    shared = _shared_list(sentence, names)
    for h in hits:
        h["attribution"] = "shared_list" if shared and len(hits) > 1 else "direct"

    seen, out = set(), []
    for h in hits:
        key = (h["endpoint"], h["value"], h["unit"], h["activity_type"])
        if key in seen:
            continue
        seen.add(key)
        h["_pos"] = h["_span"][0] if "_span" in h else 0
        h.pop("_span", None)
        out.append(h)
    return out


def _semantic_key(row: dict) -> tuple:
    return (row["compound_name"], row["virus"], row["endpoint"], float(row["value"]))


# --------------------------------------------------------------------------- #
# Audit: why did a digit-bearing sentence yield nothing?
# --------------------------------------------------------------------------- #
def _classify_missing(sentence: str) -> tuple[str, str]:
    has_pct = bool(re.search(r"\d\s*[%\uff05]", sentence))
    has_unit = bool(UNIT_RE.search(sentence))
    has_ep = bool(re.search(EP, sentence, re.I)) or bool(ZH_ENDPOINT_RE.search(sentence))
    anchor = ANCHOR_RE.search(sentence)

    if has_pct or has_unit:
        if has_ep:
            return "ambiguous", "endpoint present but no safe value pairing"
        if anchor:
            return "ambiguous", f"activity anchor '{anchor.group(0)}' without a safe value"
        return "unit_only", "number+unit/% but no activity anchor"
    if has_ep:
        return "other", "endpoint named but no numeric value"
    if anchor:
        return "other", f"qualitative activity statement ('{anchor.group(0)}')"
    return "no_endpoint", "digits are incidental (names, years, kDa, fold change)"


# --------------------------------------------------------------------------- #
# Plant-virus scope
# --------------------------------------------------------------------------- #
def _plant_virus_names() -> set[str]:
    """Species names present in the plant-virus sequence snapshot."""
    names: set[str] = set()
    if not os.path.exists(FULL_INFO):
        return names
    with open(FULL_INFO, encoding="utf-8", errors="ignore") as fh:
        header = fh.readline().rstrip("\n").split("\t")
        try:
            i_ictv = header.index("Species_ICTV")
            i_ncbi = header.index("Species_NCBI")
        except ValueError:
            return names
        for line in fh:
            parts = line.rstrip("\n").split("\t")
            for i in (i_ictv, i_ncbi):
                if i < len(parts) and parts[i].strip():
                    names.add(parts[i].strip().lower())
    return names


# --------------------------------------------------------------------------- #
# Output
# --------------------------------------------------------------------------- #
REVIEW_FIELDS = [
    "activity_id", "compound_name", "virus", "virus_scope", "endpoint", "value",
    "unit", "test_concentration", "doi", "pmid", "evidence",
    "activity_type", "value_low", "value_high", "value_qualifier",
    "unit_missing", "match_rule", "anchor", "attribution",
]
NOT_EXTRACTED_FIELDS = [
    "compound_name", "virus", "virus_scope", "reason", "detail", "has_unit",
    "has_percent", "doi", "pmid", "evidence",
]


def _atomic_write(path: str, text: str) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    os.replace(tmp, path)


def _json_text(obj: dict, compact: bool) -> str:
    if compact:
        return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True)


def _load_previous(path: str) -> list[dict]:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh).get("activities") or []
    except (OSError, ValueError):
        return []


# The 13 rows produced by the first conservative version.  They must stay in the
# output: the comparison is (compound, virus, endpoint, value), so unit
# normalisation is free but a lost row is a regression.
BASELINE_KEYS = [
    ("Compound 5", "tomato yellow leaf curl virus", "inhibition_rate", 71.7),
    ("Compound a16", "Cucumber mosaic virus", "EC50", 18.4),
    ("3d", "Tobacco mosaic virus", "IC50", 249.0),
    ("C2", "Potato virus Y", "EC50", 198.0),
    ("Compound 11b", "HIV-1", "inhibition_rate", 77.5),
    ("Cnbf-asn", "Tomato yellow leaf curl virus-Israel", "inhibition_rate", 36.26),
    ("Compound 2i", "Tobacco mosaic virus", "EC50", 395.05),
    ("4h", "Tobacco mosaic virus", "EC50", 146.0),
    ("4h", "Tobacco mosaic virus", "EC50", 161.0),
    ("6p", "Tobacco mosaic virus", "IC50", 254.0),
    ("7a", "Tobacco mosaic virus", "IC50", 234.0),
    ("S7", "Tobacco mosaic virus", "EC50", 89.7),
    ("Rosemary essential oil", "Tobacco mosaic virus", "inhibition_rate", 76.3),
]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--compare", help="previous compound_activity.json for before/after")
    ap.add_argument("--show", type=int, default=10, help="new samples to print")
    args = ap.parse_args(argv)

    # Snapshot the previous output before anything is overwritten.
    prev = _load_previous(args.compare or OUT_PATH)

    with open(IN_PATH, encoding="utf-8") as fh:
        doc = json.load(fh)
    plant_names = _plant_virus_names()
    known_names = {
        str(c.get("name") or "").strip().lower()
        for c in doc.get("compounds") or []
        if c.get("name")
    }

    rows: list[dict] = []
    skipped: list[dict] = []
    for c in doc.get("compounds") or []:
        name = c.get("name")
        for v in c.get("viruses") or []:
            sentence = v.get("evidence") or ""
            virus = v.get("virus")
            hits = extract(sentence, name, known_names)
            scope = "plant" if str(virus or "").lower() in plant_names else "other"
            if not hits:
                if re.search(r"\d", sentence):
                    reason, detail = _classify_missing(sentence)
                    skipped.append(
                        {
                            "compound_name": name,
                            "virus": virus,
                            "virus_scope": scope,
                            "reason": reason,
                            "detail": detail,
                            "has_unit": "1" if UNIT_RE.search(sentence) else "0",
                            "has_percent": "1" if re.search(r"\d\s*[%\uff05]", sentence) else "0",
                            "doi": v.get("doi"),
                            "pmid": v.get("pmid"),
                            "evidence": sentence,
                        }
                    )
                continue
            for h in hits:
                rows.append(
                    {
                        "compound_name": name,
                        "virus": virus,
                        "virus_scope": scope,
                        "endpoint": h["endpoint"],
                        "value": h["value"],
                        "unit": h["unit"],
                        "test_concentration": _test_concentration(sentence, h["_pos"]),
                        "evidence": sentence,
                        "doi": v.get("doi"),
                        "pmid": v.get("pmid"),
                        "years": v.get("years"),
                        "evidence_class": "literature_snippet",
                        "verification": "unverified",
                        "activity_type": h["activity_type"],
                        "value_low": h["value_low"],
                        "value_high": h["value_high"],
                        "value_qualifier": h["value_qualifier"],
                        "unit_missing": h["unit_missing"],
                        "match_rule": h["match_rule"],
                        "anchor": h["anchor"],
                        "attribution": h["attribution"],
                    }
                )

    for i, r in enumerate(rows, 1):
        r["activity_id"] = f"PVDB-A{i:05d}"

    out = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "data/site/antivirals.json (evidence sentences)",
        "scope": "explicit endpoint+value pairs only; snippet-level, unverified",
        "total": len(rows),
        "plant_activities": sum(1 for r in rows if r["virus_scope"] == "plant"),
        "compounds": len({r["compound_name"] for r in rows}),
        "viruses": len({r["virus"] for r in rows}),
        "endpoints": sorted({r["endpoint"] for r in rows}),
        "activity_types": sorted({r["activity_type"] for r in rows}),
        "not_extracted": len(skipped),
        "activities": rows,
    }

    os.makedirs(OUT_DIR, exist_ok=True)
    _atomic_write(OUT_PATH, _json_text(out, False))
    _atomic_write(PUB_PATH, _json_text(out, True))

    sio = io.StringIO()
    w = csv.DictWriter(sio, delimiter="\t", fieldnames=REVIEW_FIELDS, lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: r.get(k) for k in REVIEW_FIELDS})
    _atomic_write(TSV_PATH, sio.getvalue())

    sio = io.StringIO()
    w = csv.DictWriter(sio, delimiter="\t", fieldnames=NOT_EXTRACTED_FIELDS, lineterminator="\n")
    w.writeheader()
    for r in skipped:
        w.writerow({k: r.get(k) for k in NOT_EXTRACTED_FIELDS})
    _atomic_write(NOT_EXTRACTED_PATH, sio.getvalue())

    # ---------------- before / after ---------------- #
    before_keys = {_semantic_key(r) for r in prev}
    after_keys = {_semantic_key(r) for r in rows}
    lost = sorted(before_keys - after_keys)
    gained = sorted(after_keys - before_keys)
    baseline_lost = [k for k in BASELINE_KEYS if k not in after_keys]

    print(f"activities: {len(prev)} -> {len(rows)} (+{len(gained)}, -{len(lost)})")
    print(f"compounds={out['compounds']} viruses={out['viruses']} "
          f"plant_activities={out['plant_activities']}")
    print(f"endpoints={out['endpoints']}")
    print(f"activity_types={out['activity_types']}")
    if lost:
        print("REGRESSION: previously extracted rows missing now:")
        for k in lost:
            print("  ", k)
    if baseline_lost:
        print("REGRESSION: baseline rows missing now:")
        for k in baseline_lost:
            print("  ", k)
    if not lost and not baseline_lost:
        print(f"regression check: baseline {len(BASELINE_KEYS)}/{len(BASELINE_KEYS)} "
              "and all previous rows still extracted")
    if gained and args.show:
        print(f"new rows (first {args.show}):")
        for r in [r for r in rows if _semantic_key(r) in set(gained)][: args.show]:
            print(f"  {r['compound_name']} | {r['virus']} | {r['endpoint']}="
                  f"{r['value']} {r['unit']} [{r['activity_type']}] "
                  f"rule={r['match_rule']} | {r['evidence'][:110]}")

    counts = Counter(r["reason"] for r in skipped)
    print(f"not_extracted={len(skipped)} " + " ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
