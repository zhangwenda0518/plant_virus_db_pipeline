# -*- coding: utf-8 -*-
"""Deterministic end-to-end RAG metrics + light contextual compression.

No LLM judge is required: support/precision are lexical-overlap proxies that
are reproducible offline and intentionally conservative (they flag claims that
share too few content tokens with the retrieved passages).

Metrics:
- ``faithfulness``: fraction of answer claims supported by at least one passage.
- ``citation_support``: fraction of claims that cite a passage and are
  supported by that cited passage (claims without a citation count as
  unsupported for this metric).
- ``citation_precision``: fraction of citation markers that resolve to a
  returned passage id.
- ``context_precision``: when ``relevant_ids`` are provided, fraction of
  top-k passages that are relevant; otherwise mean query-overlap relevance of
  the ranked passages normalized to 0..1.

``compress_passages`` / ``compress_text`` implement optional light contextual
compression: sentence-level query-overlap scoring with a small leading-sentence
bonus, bounded per-passage and total character budgets, deterministic.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_.\-]*", re.IGNORECASE)
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?。！？；;])\s+|\n+")
_CITE_RE = re.compile(r"\[([A-Za-z]?\d{1,3}(?:\s*,\s*[A-Za-z]?\d{1,3})*)\]")
_HEADING_RE = re.compile(r"^\s*(#+|\*\*|\||[-*]\s*$)")
_META_LINE_RE = re.compile(
    r"^\s*(?:\*\*)?(?:Evidence ledger|Sources|Source|Goal|Target|Limitations|Open questions|"
    r"证据台账|来源|目标|局限|待解决问题|本节来源|Section sources|Unbound evidence|未绑定)"
    , re.IGNORECASE)


def _tokens(text: str) -> List[str]:
    raw = str(text or "")
    out: List[str] = []
    for word in _TOKEN_RE.findall(raw.lower()):
        if len(word) >= 2:
            out.append(word)
    for run in _CJK_RE.findall(raw):
        if len(run) == 1:
            out.append(run)
        else:
            out.extend(run[i:i + 2] for i in range(len(run) - 1))
    return out


def _token_set(text: str) -> set:
    return set(_tokens(text))


def _strip_citations(text: str) -> str:
    return _CITE_RE.sub(" ", str(text or ""))


def _citations_in(text: str) -> List[str]:
    found: List[str] = []
    for match in _CITE_RE.finditer(str(text or "")):
        for piece in match.group(1).split(","):
            ref = piece.strip()
            if ref and ref not in found:
                found.append(ref)
    return found


def _normalize_passage(item: Any, index: int) -> Dict[str, Any]:
    if isinstance(item, str):
        return {"id": str(index + 1), "text": item, "title": "", "source": ""}
    if isinstance(item, dict):
        pid = item.get("id", item.get("ref", index + 1))
        text = item.get("text")
        if not isinstance(text, str):
            text = str(item.get("content") or item.get("quote") or item.get("summary") or
                       item.get("snippet") or "")
        return {"id": str(pid), "text": text,
                "title": str(item.get("title") or item.get("name") or ""),
                "source": str(item.get("source") or "")}
    return {"id": str(index + 1), "text": str(item or ""), "title": "", "source": ""}


def normalize_passages(passages: Iterable[Any]) -> List[Dict[str, Any]]:
    return [_normalize_passage(item, idx) for idx, item in enumerate(passages or [])]


def extract_claims(answer: str, *, max_claims: int = 30) -> List[Dict[str, Any]]:
    """Split an answer into claim lines/sentences with citation refs."""
    claims: List[Dict[str, Any]] = []
    for raw_line in str(answer or "").splitlines():
        line = raw_line.strip()
        if not line or _HEADING_RE.match(line) or _META_LINE_RE.match(line):
            continue
        cleaned = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", line)
        if re.match(r"^\[[A-Za-z]?\d+(?:\s*,\s*[A-Za-z]?\d+)*\]", cleaned):
            continue
        for piece in _SENT_SPLIT_RE.split(cleaned):
            piece = piece.strip()
            if not piece or len(piece) < 4:
                continue
            if _META_LINE_RE.match(piece):
                continue
            claims.append({"text": piece, "citations": _citations_in(piece)})
            if len(claims) >= max_claims:
                return claims
    return claims


def _support_ratio(claim_text: str, passage_text: str) -> float:
    claim_tokens = _token_set(_strip_citations(claim_text))
    if not claim_tokens:
        return 0.0
    passage_tokens = _token_set(passage_text)
    if not passage_tokens:
        return 0.0
    overlap = len(claim_tokens & passage_tokens)
    return overlap / float(len(claim_tokens))


def _passage_map(passages: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    mapping: Dict[str, List[Dict[str, Any]]] = {}
    for idx, passage in enumerate(passages):
        keys = {str(passage.get("id") or ""), str(idx + 1)}
        for key in keys:
            if key:
                mapping.setdefault(key, []).append(passage)
    return mapping


def _claim_supported(claim: str, passages: List[Dict[str, Any]], *,
                     threshold: float = 0.34) -> Tuple[bool, float, Optional[Dict[str, Any]]]:
    best = 0.0
    best_passage = None
    for passage in passages:
        text = passage["text"] + " " + passage["title"]
        ratio = _support_ratio(claim, text)
        if ratio > best:
            best = ratio
            best_passage = passage
    return best >= threshold, best, best_passage


def evaluate_rag_sample(query: str, answer: str,
                        passages: Iterable[Any],
                        *, citations: Optional[Sequence[Any]] = None,
                        relevant_ids: Optional[Sequence[Any]] = None,
                        support_threshold: float = 0.34) -> Dict[str, Any]:
    psg = normalize_passages(passages)
    if citations and not psg:
        # citations may carry text/titles directly when passages are not separate
        psg = normalize_passages(citations)
    pmap = _passage_map(psg)
    claims = extract_claims(answer)
    supported_flags: List[bool] = []
    cited_supported_flags: List[bool] = []
    unsupported: List[Dict[str, Any]] = []
    for claim in claims:
        ok, score, best = _claim_supported(claim["text"], psg, threshold=support_threshold)
        supported_flags.append(ok)
        cited_psgs: List[Dict[str, Any]] = []
        for ref in claim["citations"]:
            for p in pmap.get(ref, []):
                if p not in cited_psgs:
                    cited_psgs.append(p)
        if cited_psgs and ok:
            cited_ok, _, _ = _claim_supported(claim["text"], cited_psgs,
                                              threshold=support_threshold)
        else:
            cited_ok = False
        if claim["citations"]:
            cited_supported_flags.append(bool(cited_ok))
        if not ok:
            unsupported.append({"text": claim["text"], "citations": claim["citations"],
                                "best_support": round(score, 4),
                                "best_passage": best["id"] if best else None})
    faithfulness = (sum(supported_flags) / len(supported_flags)) if supported_flags else None
    # citation_support denominator = all claims (uncited claims count as unsupported)
    citation_support = ((sum(1 for claim, ok in zip(claims, supported_flags)
                             if ok and claim["citations"])) / len(claims)) if claims else None
    all_markers: List[str] = []
    for claim in claims:
        for ref in claim["citations"]:
            if ref not in all_markers:
                all_markers.append(ref)
    if all_markers:
        resolved = [ref for ref in all_markers if ref in pmap]
        citation_precision = len(resolved) / float(len(all_markers))
    else:
        citation_precision = None
    query_tokens = _token_set(query)
    if relevant_ids is not None:
        rel_set = {str(x) for x in relevant_ids}
        if psg:
            context_precision = sum(1 for p in psg if str(p["id"]) in rel_set) / float(len(psg))
        else:
            context_precision = None
    else:
        scores = []
        for passage in psg:
            pt = _token_set(passage["text"] + " " + passage["title"])
            scores.append((len(query_tokens & pt) / len(query_tokens)) if query_tokens else 0.0)
        if scores:
            # rank-weighted mean relevance (earlier passages count more)
            weights = [1.0 / (1.0 + 0.1 * i) for i in range(len(scores))]
            context_precision = sum(s * w for s, w in zip(scores, weights)) / sum(weights)
        else:
            context_precision = None
    return {
        "claims_total": len(claims),
        "claims_supported": sum(supported_flags),
        "faithfulness": round(faithfulness, 4) if faithfulness is not None else None,
        "citation_support": round(citation_support, 4) if citation_support is not None else None,
        "citation_precision": round(citation_precision, 4) if citation_precision is not None else None,
        "context_precision": round(context_precision, 4) if context_precision is not None else None,
        "unsupported_claims": unsupported[:10],
        "passages": len(psg),
        "citation_markers": all_markers,
    }


def aggregate_rag_metrics(samples: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Mean metrics across samples (None values ignored, count reported)."""
    keys = ("faithfulness", "citation_support", "citation_precision", "context_precision")
    out: Dict[str, Any] = {"samples": len(samples), "metrics": {}, "counts": {}}
    for key in keys:
        values = [s.get(key) for s in samples if isinstance(s.get(key), (int, float))]
        out["counts"][key] = len(values)
        out["metrics"][key] = round(sum(values) / len(values), 4) if values else None
    out["claims_total"] = sum(int(s.get("claims_total") or 0) for s in samples)
    out["claims_supported"] = sum(int(s.get("claims_supported") or 0) for s in samples)
    return out


# ------------------------------------------------------------ compression
def _split_sentences(text: str) -> List[str]:
    out: List[str] = []
    for line in str(text or "").splitlines():
        for piece in _SENT_SPLIT_RE.split(line):
            piece = piece.strip()
            if piece:
                out.append(piece)
    return out


def compress_text(query: str, text: str, *, max_chars: int = 1200,
                  min_chars: int = 120) -> Dict[str, Any]:
    """Keep the most query-relevant sentences (leading sentence gets a bonus)."""
    raw = str(text or "")
    if len(raw) <= max_chars:
        return {"text": raw, "before_chars": len(raw), "after_chars": len(raw),
                "changed": False, "sentences_kept": len(_split_sentences(raw))}
    sentences = _split_sentences(raw)
    if not sentences:
        return {"text": raw[:max_chars], "before_chars": len(raw),
                "after_chars": min(len(raw), max_chars), "changed": True, "sentences_kept": 0}
    q_terms = _token_set(query)

    def _relevant_window(sent: str) -> str:
        if len(sent) <= max_chars:
            return sent
        low = sent.lower()
        positions = [low.find(t) for t in q_terms if t and low.find(t) >= 0]
        center = min(positions) if positions else 0
        start = max(0, center - max(80, max_chars // 3))
        return sent[start:start + max_chars]

    sentences = [_relevant_window(sent) for sent in sentences]
    scored = []
    for idx, sent in enumerate(sentences):
        st = _token_set(sent)
        overlap = (len(q_terms & st) / len(q_terms)) if q_terms else 0.0
        bonus = 0.25 if idx == 0 else (0.1 if idx == 1 else 0.0)
        scored.append((overlap + bonus, -idx, idx, sent))
    scored.sort(reverse=True)
    keep_idx = set()
    used = 0
    for score, _neg, idx, sent in scored:
        cost = len(sent) + 1
        if used + cost > max_chars and len(keep_idx) > 0:
            continue
        keep_idx.add(idx)
        used += cost
        if used >= max_chars:
            break
    if not keep_idx:
        return {"text": raw[:max_chars], "before_chars": len(raw),
                "after_chars": min(len(raw), max_chars), "changed": True, "sentences_kept": 0}
    selected = [sentences[i] for i in range(len(sentences)) if i in keep_idx]
    out = " ".join(selected)
    if len(out) > max_chars:
        out = out[:max_chars - 1].rstrip() + "…"
    return {"text": out, "before_chars": len(raw), "after_chars": len(out),
            "changed": out != raw, "sentences_kept": len(selected)}


def compress_passages(query: str, passages: Iterable[Any], *,
                      max_total_chars: int = 4000,
                      max_per_passage: int = 900,
                      max_passages: int = 6) -> Dict[str, Any]:
    """Compress and bound retrieved passages before putting them in context."""
    psg = normalize_passages(passages)
    if not psg:
        return {"passages": [], "before_chars": 0, "after_chars": 0,
                "kept": 0, "dropped": 0}
    before = sum(len(p["text"]) for p in psg)
    q_terms = _token_set(query)
    ranked = sorted(
        enumerate(psg),
        key=lambda pair: (-(len(q_terms & _token_set(pair[1]["text"] + " " + pair[1]["title"]))),
                          pair[0]))
    kept: List[Dict[str, Any]] = []
    used = 0
    for _idx, passage in ranked[:max(1, int(max_passages))]:
        room = min(int(max_per_passage), max_total_chars - used)
        if room < 40:
            break
        comp = compress_text(query, passage["text"], max_chars=room)
        text = comp["text"]
        if not text.strip():
            continue
        entry = dict(passage)
        entry["text"] = text
        entry["compressed"] = bool(comp["changed"])
        entry["before_chars"] = len(passage["text"])
        kept.append(entry)
        used += len(text)
    after = sum(len(p["text"]) for p in kept)
    return {"passages": kept, "before_chars": before, "after_chars": after,
            "kept": len(kept), "dropped": len(psg) - len(kept)}


def load_rag_samples(path: str) -> List[Dict[str, Any]]:
    from pathlib import Path
    rows: List[Dict[str, Any]] = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        item = json.loads(line)
        if isinstance(item, dict):
            rows.append(item)
    return rows
