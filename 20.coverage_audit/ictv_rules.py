# -*- coding: utf-8 -*-
"""ICTV name-format rules, shared by the coverage audit and the layer rebuild.

official = a formal ICTV binomial (``Begomovirus coheni``) or a retained
abbreviation (``Cucumovirus CMV``); pending = everything else (``Begomovirus
sp.``, isolate codes, descriptive names). This is a name-format heuristic, not
an official ICTV status — the audit says so in its summary block too.
"""
import re

ICTV_BINOMIAL_RE = re.compile(
    r"^[A-Z][A-Za-z]*(?:virus|viroid|satellite)\s+[a-z][a-z0-9\-]*$")
ICTV_ABBREV_RE = re.compile(r"^[A-Z][A-Za-z]*(?:virus|viroid|satellite)\s+[A-Z]{2,6}$")


def ictv_status(name: str) -> str:
    """official = matches an ICTV binomial form; pending = not yet recorded."""
    n = (name or "").strip()
    if ICTV_BINOMIAL_RE.match(n) or ICTV_ABBREV_RE.match(n):
        return "official"
    return "pending"
