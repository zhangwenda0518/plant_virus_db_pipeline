# -*- coding: utf-8 -*-
"""Completeness-oriented answer rewrite (replaces the rejected prune-style pass).

Why: on the 594 full run, of the failures where all gold facts were present in
the retrieved fragments, ~46% were omissions and ~26% were refusals/denials
despite the evidence. A pruning verifier cannot fix either: it deletes
unsupported claims but cannot add missing facts, and when the draft refuses it
agrees with the same fragments. This module instead:

  1. asks the model to enumerate the question's atomic requirements,
  2. to quote the supporting sentence + [n] for each (or mark it unsupported),
  3. to write the final answer covering every supported requirement,
  4. and, when the draft is a refusal, first re-scans the fragments for the
     question's distinctive terms and injects the hits ("X does appear in [5]")
     so the model does not conclude "not mentioned" without checking.

Env (all default off/neutral):
  KNOWLEDGE_COMPLETENESS=1
  KNOWLEDGE_COMPLETENESS_TIMEOUT=120
  KNOWLEDGE_COMPLETENESS_MAX_TOKENS=3500

Public API: is_refusal(text), rescan_terms(question, fragments), complete(...).
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request

ENABLED = os.environ.get("KNOWLEDGE_COMPLETENESS", "0").strip().lower() not in (
    "0", "false", "no", "off", "")
TIMEOUT = float(os.environ.get("KNOWLEDGE_COMPLETENESS_TIMEOUT", "120"))
MAX_TOKENS = int(os.environ.get("KNOWLEDGE_COMPLETENESS_MAX_TOKENS", "3500"))
DEFAULT_URL = "https://api.deepseek.com/v1/chat/completions"

REFUSAL_RE = re.compile(
    r"(the (?:retrieved )?fragments do(?:es)? not|could not find|no fragment|"
    r"none of the (?:retrieved )?fragments|not (?:stated|specified|mentioned|described) in the "
    r"(?:provided |retrieved )?fragments|fragments (?:do|does) not contain|"
    r"fragments do not (?:state|give|provide)|"
    r"数据库中暂未|未检索到|片段中(?:并)?未|无法从(?:检索)?片段|检索片段未)",
    re.I)

GENERIC = {
    "virus", "viruses", "viroid", "viroids", "plant", "plants", "host", "hosts",
    "species", "genus", "family", "strain", "isolate", "genome", "protein",
    "proteins", "sequence", "sequences", "infection", "infected", "disease",
    "diseases", "symptom", "symptoms", "transmission", "vector", "vectors",
    "which", "what", "where", "when", "how", "why", "does", "do", "did",
    "the", "and", "for", "with", "from", "that", "this", "these", "those",
    "according", "reported", "described", "reference", "fragments", "evidence",
    "information", "answer", "question", "name", "named", "type", "types",
}

PROMPT = """You improve a retrieval-augmented answer for a plant-virology knowledge base.

You receive QUESTION, EVIDENCE (numbered fragments [1]..[n]) and DRAFT (the current answer).

Return ONE JSON object with exactly two keys:
{{"requirements": [{{"item": "...", "support": "...", "cite": 2}}], "answer": "..."}}

Procedure:
1. requirements: list at most 6 atomic facts the question asks for. For each:
   - support: a short VERBATIM quote from a fragment that states it;
   - cite: that fragment's number.
   If no fragment states it, use support="" and cite=0.
2. answer: the FINAL answer. Cover every requirement with cite>0, putting the
   matching [n] after each claim. For requirements with cite=0, add one short
   sentence each saying the retrieved fragments do not cover it (in the
   question's language). Never add facts that are absent from EVIDENCE. Keep the
   question's language. You may keep the DRAFT's section structure, but
   completeness and accuracy take priority.

Rules:
- Only cite numbers within 1..n.
- Do not mention the requirements list, the JSON, or this procedure inside "answer".
- If the DRAFT is already complete and accurate, return it essentially unchanged.
- Output valid JSON only.

QUESTION:
{question}

EVIDENCE:
{evidence}
{hint}
DRAFT:
{draft}
"""

HINT = """
RESCAN NOTE: the draft claims the evidence lacks the answer, but these terms from
the question DO occur in the evidence: {hits}. Check those fragments before
concluding that anything is missing.
"""

STOP_PUNCT = re.compile(r"^[\W_]+$", re.UNICODE)


def is_refusal(text: str, head: int = 400) -> bool:
    return bool(REFUSAL_RE.search((text or "")[:head]))


def _fragment_body(frag: str) -> str:
    """Drop the '[n] [SOURCE] title -- Section' header line, keep the text."""
    parts = (frag or "").split("\n", 1)
    return parts[1] if len(parts) > 1 and parts[0].lstrip().startswith("[") else (frag or "")


def rescan_terms(question: str, fragments: list, max_terms: int = 4) -> list:
    """Distinctive question terms that literally occur in a few fragments.

    Only terms that can plausibly point at the answer are kept: quoted phrases,
    acronyms, numbers with units, Capitalised proper nouns, Latin binomials and
    "<name> virus/viroid" phrases. A term found in more than three fragments is
    dropped as boilerplate (this is what kept "phytosanitary"/"notification"
    from producing useless hints in the first version).

    Returns [(term, fragment_number, snippet)], deduplicated, best first.
    """
    q = question or ""
    cands = []
    for m in re.finditer(r"[\"“]([^\"”]{3,60})[\"”]", q):
        cands.append((3, m.group(1)))
    for m in re.finditer(r"\b[A-Z]{2,}[A-Za-z0-9-]*\b", q):
        cands.append((3, m.group(0)))
    for m in re.finditer(r"\b\d+(?:[.,]\d+)?\s*(?:%|nt|kb|kbp|bp|nm|kda|days?|hours?|h)\b", q, re.I):
        cands.append((3, m.group(0)))
    for m in re.finditer(r"\b[A-Z][a-z]{3,}\s+[a-z]{3,}\b", q):
        cands.append((2, m.group(0)))
    for m in re.finditer(r"\b(?:[a-z]+\s+){0,2}(?:virus|viroid)\b", q, re.I):
        cands.append((2, m.group(0).strip()))
    for m in re.finditer(r"\b[A-Z][a-z]{3,}\b", q):
        cands.append((1, m.group(0)))

    seen, terms = set(), []
    for pri, raw in sorted(cands, key=lambda x: -x[0]):
        t = raw.strip(" .,;:()[]")
        low = t.lower()
        if len(low) < 4 or low in GENERIC or low in seen:
            continue
        if STOP_PUNCT.match(t):
            continue
        seen.add(low)
        terms.append(t)
        if len(terms) >= 10:
            break

    per_term = {}
    for n, frag in enumerate(fragments or [], 1):
        body = _fragment_body(frag).lower()
        for t in terms:
            low = t.lower()
            pat = r"\b" + re.escape(low) + r"\b"
            m = re.search(pat, body)
            if not m:
                continue
            slot = per_term.setdefault(low, [t, [], None])
            slot[1].append(n)
            if slot[2] is None:
                slot[2] = body[max(0, m.start() - 40): m.end() + 40].replace("\n", " ").strip()

    hits = [(t, ns[0], len(ns), snip) for t, ns, snip in per_term.values() if 0 < len(ns) <= 3]
    hits.sort(key=lambda h: (h[2], h[0]))
    return [(t, n, snip) for t, n, _cnt, snip in hits[:max_terms]]


def _sanitize(answer: str, n_frags: int) -> tuple:
    bad = 0

    def repl(m):
        nonlocal bad
        try:
            k = int(m.group(1))
        except (TypeError, ValueError):
            return m.group(0)
        if 1 <= k <= n_frags:
            return m.group(0)
        bad += 1
        return ""

    return re.sub(r"\[(\d+)\]", repl, answer or ""), bad


def _post(url: str, payload: dict, key: str, timeout: float) -> dict:
    body = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=body, headers={
        "Content-Type": "application/json",
        "Authorization": "Bearer " + key,
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def complete(question: str, fragments: list, draft: str, key: str,
             api_url: str = "", model: str = "deepseek-chat",
             timeout: float = 0.0) -> tuple:
    """Rewrite `draft` into a completeness-checked answer.

    Returns (answer, info). On any failure or a degenerate rewrite the original
    draft is returned unchanged, so callers can enable this without a fallback.
    """
    t0 = time.time()
    info = {"status": "skipped", "ms": 0, "n_frags": len(fragments or []),
            "refusal": False, "rescan": 0, "changed": False, "dropped_citations": 0}
    draft = draft or ""
    if not key:
        return draft, info
    if not question or not fragments or not draft:
        return draft, info

    reason = is_refusal(draft)
    info["refusal"] = reason
    hint = ""
    if reason:
        hits = rescan_terms(question, fragments)
        info["rescan"] = len(hits)
        if hits:
            hint = HINT.format(hits=", ".join(f'"{t}" [{n}]' for t, n, _ in hits))

    evidence = "\n\n".join(fragments)
    prompt = PROMPT.format(question=question, evidence=evidence, hint=hint, draft=draft)
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0,
        "max_tokens": MAX_TOKENS,
        "response_format": {"type": "json_object"},
    }
    try:
        data = _post((api_url or DEFAULT_URL), payload, key, timeout or TIMEOUT)
        content = data["choices"][0]["message"].get("content") or ""
        obj = json.loads(content)
        ans = (obj.get("answer") or "").strip()
    except Exception as e:  # noqa: BLE001
        info["status"] = "error"
        info["error"] = str(e)[:160]
        info["ms"] = int((time.time() - t0) * 1000)
        return draft, info

    ans, bad = _sanitize(ans, len(fragments))
    ans = ans.strip()
    info["dropped_citations"] = bad
    # degenerate rewrites are rejected: empty, much shorter, or a refusal where
    # the draft was not one
    if not ans or len(ans) < 0.5 * len(draft) or (is_refusal(ans) and not reason):
        info["status"] = "degenerate"
        info["ms"] = int((time.time() - t0) * 1000)
        return draft, info

    info["status"] = "ok"
    info["changed"] = ans != draft
    info["out_chars"] = len(ans)
    info["ms"] = int((time.time() - t0) * 1000)
    return ans, info
