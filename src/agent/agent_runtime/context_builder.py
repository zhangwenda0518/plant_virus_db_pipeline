# -*- coding: utf-8 -*-
"""GSSC-style context builder with relevance/recency scoring and reserve ratio.

Context packets carry a kind (``state`` or ``evidence``), source, timestamp,
base relevance and a ``pinned`` flag.  Selection:

1. Rank all non-pinned packets by a weighted score (base relevance + query
   term overlap + exponential recency decay).
2. Fill the "working" share of the budget (``1 - reserve_ratio``) with the
   highest-scoring packets.
3. Fill the remaining ``reserve_ratio`` share with the newest unselected
   packets, so fresh evidence is never crowded out by older high-relevance
   background.

Rendered text uses explicit ``[State]`` and ``[Evidence]`` blocks.  The
builder is deterministic and never performs I/O or model calls.
"""
from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional

DEFAULT_BUDGET_CHARS = 2400
DEFAULT_RESERVE_RATIO = 0.2
DEFAULT_HALF_LIFE_S = 3600.0
MAX_RESERVE_RATIO = 0.6


@dataclass
class ContextPacket:
    content: str
    kind: str = "evidence"          # state | evidence
    source: str = ""
    timestamp: float = field(default_factory=time.time)
    relevance: float = 0.5
    pinned: bool = False
    meta: Dict[str, Any] = field(default_factory=dict)

    def render(self) -> str:
        body = " ".join(str(self.content or "").split())
        if not body:
            return ""
        prefix = "- [%s]" % (self.source or self.kind)
        return "%s %s" % (prefix, body)


@dataclass
class ContextBundle:
    state_text: str
    evidence_text: str
    text: str
    selected: List[ContextPacket] = field(default_factory=list)
    dropped: List[ContextPacket] = field(default_factory=list)
    scores: List[Dict[str, Any]] = field(default_factory=list)
    used_chars: int = 0
    reserve_chars: int = 0
    reserve_ratio: float = DEFAULT_RESERVE_RATIO
    budget_chars: int = DEFAULT_BUDGET_CHARS


def _terms(text: str) -> List[str]:
    return [t for t in re.split(r"\W+", str(text or "").lower()) if len(t) >= 2][:16]


class ContextBuilder:
    """Collect, score, and render context packets into State/Evidence blocks."""

    def __init__(self, *, budget_chars: int = DEFAULT_BUDGET_CHARS,
                 reserve_ratio: float = DEFAULT_RESERVE_RATIO,
                 now: Optional[float] = None,
                 half_life_s: float = DEFAULT_HALF_LIFE_S):
        self.budget_chars = max(240, int(budget_chars or DEFAULT_BUDGET_CHARS))
        try:
            ratio = float(reserve_ratio)
        except (TypeError, ValueError):
            ratio = DEFAULT_RESERVE_RATIO
        if ratio != ratio:  # NaN
            ratio = DEFAULT_RESERVE_RATIO
        self.reserve_ratio = max(0.0, min(MAX_RESERVE_RATIO, ratio))
        self.now = now
        self.half_life_s = max(1.0, float(half_life_s or DEFAULT_HALF_LIFE_S))
        self._packets: List[ContextPacket] = []

    def add(self, content: str, *, kind: str = "evidence", source: str = "",
            timestamp: Optional[float] = None, relevance: float = 0.5,
            pinned: bool = False, meta: Optional[Dict[str, Any]] = None) -> Optional[ContextPacket]:
        text = " ".join(str(content or "").split())
        if not text:
            return None
        packet = ContextPacket(
            content=text, kind=("state" if str(kind).lower() == "state" else "evidence"),
            source=str(source or "")[:80], timestamp=float(timestamp if timestamp is not None else
                                                           (self.now if self.now is not None else time.time())),
            relevance=max(0.0, min(1.0, float(relevance))), pinned=bool(pinned),
            meta=dict(meta or {}))
        self._packets.append(packet)
        return packet

    def add_packet(self, packet: ContextPacket) -> None:
        if isinstance(packet, ContextPacket):
            self._packets.append(packet)

    def packets(self) -> List[ContextPacket]:
        return list(self._packets)

    def _score(self, packet: ContextPacket, query_terms: List[str], now: float) -> Dict[str, float]:
        age = max(0.0, now - float(packet.timestamp or now))
        recency = math.pow(0.5, age / self.half_life_s)
        content_low = str(packet.content or "").lower()
        if query_terms:
            overlap = sum(1 for t in query_terms if t in content_low) / float(len(query_terms))
        else:
            overlap = 0.0
        kind_boost = 0.15 if packet.kind == "state" else 0.0
        score = (0.50 * packet.relevance + 0.30 * overlap + 0.25 * recency + kind_boost)
        if packet.pinned:
            score += 1.0
        return {"score": round(score, 4), "relevance": packet.relevance,
                "recency": round(recency, 4), "overlap": round(overlap, 4)}

    def select(self, *, query: str = "", budget_chars: Optional[int] = None,
               now: Optional[float] = None) -> Dict[str, Any]:
        budget = max(120, int(budget_chars or self.budget_chars))
        ts_now = float(now if now is not None else
                       (self.now if self.now is not None else time.time()))
        reserve = int(round(budget * self.reserve_ratio))
        working_budget = max(60, budget - reserve)
        q_terms = _terms(query)
        scored = [(p, self._score(p, q_terms, ts_now)) for p in self._packets if p.render()]
        # deterministic tie-break: score desc, timestamp desc, original order
        ranked = sorted(enumerate(scored),
                        key=lambda pair: (-pair[1][1]["score"], -pair[1][0].timestamp, pair[0]))
        chosen: List[ContextPacket] = []
        chosen_ids = set()
        used = 0
        dropped: List[ContextPacket] = []
        score_rows: List[Dict[str, Any]] = []

        def _try_add(packet: ContextPacket, info: Dict[str, float], limit: int) -> bool:
            nonlocal used
            line = packet.render()
            cost = len(line) + 1
            if used + cost > limit:
                return False
            chosen_packet = packet
            if used + len(line) > limit:
                # truncate only the final slot to use leftover characters
                room = max(8, limit - used)
                shortened = " ".join(str(packet.content or "").split())[:max(0, room - 12)].rstrip() + "…"
                chosen_packet = ContextPacket(
                    content=shortened, kind=packet.kind, source=packet.source,
                    timestamp=packet.timestamp, relevance=packet.relevance,
                    pinned=packet.pinned, meta=packet.meta)
                if used + len(chosen_packet.render()) + 1 > limit:
                    return False
            chosen.append(chosen_packet)
            chosen_ids.add(id(packet))
            used += len(chosen_packet.render()) + 1
            score_rows.append({"source": packet.source, "kind": packet.kind,
                               "content_preview": packet.content[:120],
                               "score": info["score"], "recency": info["recency"],
                               "relevance": info["relevance"], "overlap": info["overlap"],
                               "pinned": packet.pinned})
            return True

        # pinned state/task packets first (always included if they fit)
        for idx, (packet, info) in ranked:
            if packet.pinned:
                if not _try_add(packet, info, budget):
                    dropped.append(packet)
                    score_rows.append({"source": packet.source, "kind": packet.kind,
                                       "dropped": "over_budget", **info})

        # working share by score (non-pinned)
        for idx, (packet, info) in ranked:
            if id(packet) in chosen_ids or packet.pinned:
                continue
            if not _try_add(packet, info, working_budget):
                continue

        # reserve share filled with newest remaining packets
        newest = sorted([p for p in self._packets if p.render() and id(p) not in chosen_ids],
                        key=lambda p: (-p.timestamp, self._packets.index(p)))
        for packet in newest:
            info = self._score(packet, q_terms, ts_now)
            _try_add(packet, info, budget)

        for packet in self._packets:
            if packet.render() and id(packet) not in chosen_ids:
                dropped.append(packet)
        return {"selected": chosen, "dropped": dropped, "scores": score_rows,
                "used_chars": used, "reserve_chars": reserve,
                "reserve_ratio": self.reserve_ratio, "budget_chars": budget}

    def build(self, *, query: str = "", budget_chars: Optional[int] = None,
              now: Optional[float] = None) -> ContextBundle:
        sel = self.select(query=query, budget_chars=budget_chars, now=now)
        selected: List[ContextPacket] = sel["selected"]
        state_lines = [p.render() for p in selected if p.kind == "state" and p.render()]
        evidence_lines = [p.render() for p in selected if p.kind != "state" and p.render()]
        if not state_lines:
            state_lines = ["- (no state packets)"]
        if not evidence_lines:
            evidence_lines = ["- (no tool evidence yet; every number and claim must come from "
                              "tool results in this turn)"]
        state_text = "[State]\n" + "\n".join(state_lines)
        evidence_text = "[Evidence]\n" + "\n".join(evidence_lines)
        return ContextBundle(
            state_text=state_text, evidence_text=evidence_text,
            text=state_text + "\n" + evidence_text,
            selected=selected, dropped=sel["dropped"], scores=sel["scores"],
            used_chars=sel["used_chars"], reserve_chars=sel["reserve_chars"],
            reserve_ratio=sel["reserve_ratio"], budget_chars=sel["budget_chars"])
