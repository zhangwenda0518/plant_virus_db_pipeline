#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ncbi_product_check.py -- screen ORF product names for GenBank submission.

Called by the ``/ncbi_export/<job_id>`` route of ``app.py``.  Pure standard
library.  It reads nothing and writes nothing: ``check_rows(rows)`` takes the
rows already loaded from ``orfs_annotated.tsv`` and returns one result per ORF.

The 19-column ``orfs_annotated.tsv`` contract is *not* touched.  Warnings are
written to a separate ``ncbi_product_check.tsv`` inside the submission zip.

Warning codes (one entry per rule hit, severity is always "warn")
-----------------------------------------------------------------
``non_ascii``      product contains characters outside ASCII
``forbidden_char`` product contains one of  % " ' \\ ;
``outer_space``    product has leading/trailing whitespace
``double_space``   product contains a run of two or more spaces/tabs
``too_long``       product is longer than 240 characters (cds_to_tbl truncates)
``bare_orf``       product starts with ``ORF<digit>`` and has no description
``putative_mixed`` a hedge word is mixed with a function term in a phrasing
                   NCBI dislikes; use "putative X protein" or "X-like protein"

An empty product is **not** warned about: ``cds_to_tbl.clean_product`` already
substitutes "hypothetical protein" when it writes the .tbl, so warning here
would be noise.

Usage::

    import ncbi_product_check
    report = ncbi_product_check.check_rows(rows)
"""

import re

#: Hedges that must not be glued to a bare function noun.
HEDGE_WORDS = (
    "putative", "possible", "probable", "uncharacterized", "hypothetical",
)

#: Function nouns that make a hedged product suspicious when the phrase does
#: not follow the accepted "putative X protein" / "X-like protein" shapes.
FUNCTION_WORDS = (
    "protein", "polyprotein", "peptide", "polypeptide",
    "polymerase", "replicase", "transcriptase", "reverse transcriptase",
    "helicase", "protease", "peptidase", "proteinase",
    "nuclease", "endonuclease", "exonuclease", "ligase", "kinase",
    "synthase", "synthetase", "transferase", "methyltransferase",
    "oxidase", "reductase", "atpase", "gtpase", "chaperone",
    "coat", "capsid", "movement", "transport", "silencing", "suppressor",
    "terminase", "integrase", "structural", "nonstructural",
    "vpg", "rdrp", "mp", "cp", "hc-pro",
)

_HEDGE_RE = re.compile(r"\b(?:%s)\b" % "|".join(HEDGE_WORDS), re.I)
_FUNC_RE = re.compile(r"\b(?:%s)\b" % "|".join(
    re.escape(w) for w in FUNCTION_WORDS), re.I)

#: Products that already use an NCBI-friendly shape; a hedge + function word
#: here is fine and must not be flagged.
_ACCEPTED_HEDGED = (
    re.compile(r"^(?:putative|possible|probable)(?:\s+\S+)*\s+"
               r"(?:protein|polyprotein)$", re.I),
    re.compile(r"^putative\s+uncharacterized\s+protein$", re.I),
    re.compile(r"^(?:hypothetical|uncharacterized)\s+protein$", re.I),
    re.compile(r"^.+[- ]like(?:\s+(?:protein|polyprotein))?$", re.I),
)

_BAD_CHARS = '%"\'\\;'
_MAX_PRODUCT_LEN = 240


def product_of(row):
    """The product string cds_to_tbl will submit for *row*.

    Same precedence as ``cds_to_tbl.main`` for ``--from orfs``:
    ``canonical_function`` then ``verbatim``.  A literal ``product`` key wins
    when present (the export route passes rows in that shape).
    """
    if row.get("product") is not None and str(row.get("product")).strip():
        return str(row["product"])
    for key in ("canonical_function", "verbatim"):
        value = row.get(key)
        # Truthiness (not strip) mirrors cds_to_tbl's
        # `r.get("canonical_function") or r.get("verbatim")`.
        if value:
            return str(value)
    return ""


def _accepted_hedged(product):
    return any(rx.match(product) for rx in _ACCEPTED_HEDGED)


def check_product(product):
    """Return the warning list for a single product string."""
    text = "" if product is None else str(product)
    if not text.strip():
        # Empty -> cds_to_tbl writes "hypothetical protein"; nothing to warn.
        return []

    warnings = []

    def add(code, message):
        warnings.append({"code": code, "message": message})

    non_ascii = sorted({ch for ch in text if ord(ch) > 127})
    if non_ascii:
        add("non_ascii",
            "product contains non-ASCII characters (%s); replace them with "
            "ASCII equivalents for a GenBank submission"
            % " ".join("U+%04X" % ord(ch) for ch in non_ascii[:8]))

    bad = sorted({ch for ch in text if ch in _BAD_CHARS})
    if bad:
        add("forbidden_char",
            "product contains character(s) NCBI handles poorly: %s; remove "
            "%% double-quote apostrophe backslash and semicolon"
            % " ".join(repr(ch) for ch in bad))

    if text != text.strip():
        add("outer_space",
            "product has leading/trailing whitespace; table2asn keeps it in "
            "the definition line -- strip it")

    if re.search(r"[ \t]{2,}", text):
        add("double_space",
            "product contains repeated spaces/tabs; collapse them to single "
            "spaces")

    if len(text) > _MAX_PRODUCT_LEN:
        add("too_long",
            "product is %d characters (limit %d); cds_to_tbl truncates it, so "
            "shorten it deliberately" % (len(text), _MAX_PRODUCT_LEN))

    stripped = text.strip()
    if re.match(r"^ORF\d", stripped) and not re.search(r"\s", stripped):
        add("bare_orf",
            "product is a bare ORF number with no description; NCBI reviewers "
            "discourage ORFxx-only names -- add a function or use "
            "'hypothetical protein'")

    if (_HEDGE_RE.search(text) and _FUNC_RE.search(text)
            and not _accepted_hedged(stripped)):
        add("putative_mixed",
            "hedge word mixed with a function term; write 'putative X protein' "
            "or 'X-like protein' instead of '<hedge> <function>'")

    return warnings


def check_rows(rows):
    """Check every ORF row.

    *rows* is an iterable of mappings with at least ``orf_id`` / ``genome`` and
    one of ``product`` / ``canonical_function`` / ``verbatim``.

    Returns a list in input order::

        [{"orf_id": ..., "genome": ..., "product": ...,
          "warnings": [{"code": ..., "message": ...}, ...]}, ...]

    Rows with an empty product are returned with an empty warning list.
    """
    report = []
    for row in rows:
        product = product_of(row)
        report.append({
            "orf_id": str(row.get("orf_id") or ""),
            "genome": str(row.get("genome") or ""),
            "product": product,
            "warnings": check_product(product),
        })
    return report


def warning_count(report):
    """Total number of warnings in a ``check_rows`` result."""
    return sum(len(item.get("warnings") or []) for item in report)


if __name__ == "__main__":  # tiny manual probe, no file I/O
    demo = [
        {"orf_id": "a", "genome": "g", "canonical_function": "putative replicase"},
        {"orf_id": "b", "genome": "g", "canonical_function": "putative coat protein"},
        {"orf_id": "c", "genome": "g", "product": "ORF7"},
        {"orf_id": "d", "genome": "g", "product": "  bad%name"},
        {"orf_id": "e", "genome": "g", "product": ""},
    ]
    for item in check_rows(demo):
        print(item["orf_id"], item["product"] or "<empty>",
              ",".join(w["code"] for w in item["warnings"]) or "-")
