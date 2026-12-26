# -*- coding: utf-8 -*-
"""Ordered system-prompt sections for question/mode-aware assembly.

Inspired by the DeepSeek Harness ``ctx.systemPrompt`` section registry: each
section has a stable name and order, optional scoped sections can override or
supplement the base, and the final prompt is rendered deterministically.  The
legacy monolithic ``SYSTEM_PROMPT`` remains the base section so existing
callers and audit hashes stay compatible.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional

REPORT_RE = re.compile(
    r"\b(?:report|review|comparison|compare|versus|vs\.?|brief|evidence appraisal|"
    r"literature review|summary table|compare and contrast)\b|"
    r"报告|综述|比较|对比|证据评估|审稿|简报|系统总结",
    re.IGNORECASE,
)

CITATION_RE = re.compile(
    r"cite|citation|in one sentence|one[- ]sentence|引用|一句话|用一句",
    re.IGNORECASE,
)
CITATION_STYLE = (
    "When the user asks to cite a specific paper or answer in one sentence, begin with "
    "'Conclusion:' and give one concise sentence using the returned citation marker [n]. "
    "Never invent a citation number or paper metadata."
)
CONCISE_STYLE = (
    "FINAL ANSWER STYLE (highest priority): Answer only what the user asked. "
    "For simple factual questions, use plain prose or 2-4 short bullets (target 80-250 words), "
    "with no Markdown section headings, no 'Conclusion / Evidence / Limitations' template, "
    "no 'Other coverage' section, no next-query suggestions, and no repetition of tool tables/cards. "
    "Mention only caveats that materially affect the answer."
)
REPORT_STYLE = (
    "FINAL ANSWER STYLE (highest priority): Answer the user's requested report/review/comparison "
    "directly and keep it focused. Use a Conclusion first, then only the evidence needed "
    "(dataset/tool + snapshot + counts/citations), then material limitations. Do not add "
    "unrequested modules, next-query suggestions, or duplicate UI tables/cards."
)


FROZEN_SECTION_NAMES = frozenset({
    "base_rules", "runtime_policy", "approval_policy", "public_identity",
    "project_instructions", "skill_catalog",
})


def section_sha256(text: str) -> str:
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()


@dataclass
class PromptSection:
    name: str
    text: str
    order: int = 100
    enabled: bool = True
    source: str = "core"
    meta: Dict[str, Any] = field(default_factory=dict)
    frozen: Optional[bool] = None

    def is_frozen(self) -> bool:
        if self.frozen is not None:
            return bool(self.frozen)
        return self.name in FROZEN_SECTION_NAMES


class PromptAssembler:
    """Deterministic ordered section renderer with prefix-freeze support.

    Frozen sections are rendered first in stable order and form the provider
    cache prefix; dynamic sections follow in their own stable order.  Within
    each group sections are sorted by ``(order, name)``.  By default the
    known stable runtime sections are frozen; arbitrary extra sections are
    dynamic unless explicitly marked ``frozen=True``.
    """

    def __init__(self, sections: Optional[Iterable[PromptSection]] = None):
        self._sections: Dict[str, PromptSection] = {}
        for section in sections or []:
            self.register(section)

    def register(self, section: PromptSection) -> None:
        if not isinstance(section, PromptSection) or not section.name:
            return
        self._sections[section.name] = section

    def remove(self, name: str) -> None:
        self._sections.pop(str(name), None)

    def get(self, name: str) -> Optional[PromptSection]:
        return self._sections.get(str(name))

    def _ordered(self, *, frozen: Optional[bool] = None) -> List[PromptSection]:
        items = [s for s in self._sections.values()
                 if s.enabled and str(s.text or "").strip()]
        if frozen is not None:
            items = [s for s in items if s.is_frozen() is bool(frozen)]
        else:
            items = sorted(items, key=lambda s: (0 if s.is_frozen() else 1,
                                                  int(s.order), s.name))
        return sorted(items, key=lambda s: (int(s.order), s.name))

    def render(self) -> str:
        return "\n\n".join(str(s.text).strip() for s in self._ordered())

    def names(self) -> List[str]:
        return [s.name for s in self._ordered()]

    def render_parts(self) -> Dict[str, Any]:
        ordered = self._ordered()
        frozen = [s for s in ordered if s.is_frozen()]
        dynamic = [s for s in ordered if not s.is_frozen()]
        prefix = "\n\n".join(str(s.text).strip() for s in frozen)
        suffix = "\n\n".join(str(s.text).strip() for s in dynamic)
        text = "\n\n".join(x for x in (prefix, suffix) if x)
        return {
            "text": text,
            "prefix": prefix,
            "dynamic": suffix,
            "prefix_sha256": section_sha256(prefix),
            "dynamic_sha256": section_sha256(suffix),
            "frozen_chars": len(prefix),
            "dynamic_chars": len(suffix),
            "frozen_sections": [
                {"name": s.name, "order": int(s.order), "source": s.source,
                 "chars": len(str(s.text).strip()),
                 "sha256": section_sha256(str(s.text).strip())} for s in frozen],
            "dynamic_sections": [
                {"name": s.name, "order": int(s.order), "source": s.source,
                 "chars": len(str(s.text).strip()),
                 "sha256": section_sha256(str(s.text).strip())} for s in dynamic],
        }


def style_section(question: str, mode: str = "fast") -> PromptSection:
    is_report = bool(REPORT_RE.search(str(question or "")))
    text = REPORT_STYLE if (mode == "report" or is_report) else CONCISE_STYLE
    return PromptSection(name="output_style", text=text, order=900, source="style")


def _build_prompt_assembler(
    base_prompt: str,
    *,
    question: str,
    mode: str = "fast",
    extra_sections: Optional[Iterable[Dict[str, Any]]] = None,
    system_extra: str = "",
    names: Optional[List[str]] = None,
    route: Optional[List[str]] = None,
    language: str = "",
    history_summary: str = "",
) -> PromptAssembler:
    assembler = PromptAssembler()
    assembler.register(PromptSection(name="base_rules", text=base_prompt, order=100,
                                     source="core", frozen=True))
    if extra_sections:
        for idx, raw in enumerate(extra_sections):
            if not isinstance(raw, dict):
                continue
            text = str(raw.get("text") or "").strip()
            if not text:
                continue
            name = str(raw.get("name") or ("extra_%d" % idx)).strip()
            try:
                order = int(raw.get("order", 200 + idx))
            except (TypeError, ValueError):
                order = 200 + idx
            frozen_raw = raw.get("frozen")
            frozen: Optional[bool] = frozen_raw if isinstance(frozen_raw, bool) else None
            if frozen is None:
                frozen = name in FROZEN_SECTION_NAMES
            assembler.register(PromptSection(
                name=name, text=text, order=order,
                enabled=bool(raw.get("enabled", True)),
                source=str(raw.get("source") or "context"),
                frozen=frozen,
            ))
    elif str(system_extra or "").strip():
        assembler.register(PromptSection(
            name="system_extra", text=str(system_extra).strip(), order=610,
            source="context", frozen=False))
    if names:
        assembler.register(PromptSection(
            name="catalog_ids", order=800, source="runtime", frozen=False,
            text="PVDP exact catalog IDs for names in this request: " + ", ".join(names)))
    if language:
        assembler.register(PromptSection(name="language", text=language, order=850,
                                         source="runtime", frozen=False))
    if route:
        assembler.register(PromptSection(
            name="suggested_sources", order=860, source="runtime", frozen=False,
            text="Suggested read-only sources for this question, if relevant: " + ", ".join(route)))
    if CITATION_RE.search(str(question or "")):
        assembler.register(PromptSection(name="citation_style", text=CITATION_STYLE,
                                         order=890, source="style", frozen=False))
    style = style_section(question, mode)
    style.frozen = False
    assembler.register(style)
    return assembler


def assemble_system_prompt(
    base_prompt: str,
    *,
    question: str,
    mode: str = "fast",
    extra_sections: Optional[Iterable[Dict[str, Any]]] = None,
    system_extra: str = "",
    names: Optional[List[str]] = None,
    route: Optional[List[str]] = None,
    language: str = "",
    history_summary: str = "",
) -> str:
    """Assemble the final system prompt from named sections (prefix-frozen)."""
    return _build_prompt_assembler(
        base_prompt, question=question, mode=mode, extra_sections=extra_sections,
        system_extra=system_extra, names=names, route=route, language=language,
        history_summary=history_summary).render()


def assemble_system_prompt_parts(
    base_prompt: str,
    *,
    question: str,
    mode: str = "fast",
    extra_sections: Optional[Iterable[Dict[str, Any]]] = None,
    system_extra: str = "",
    names: Optional[List[str]] = None,
    route: Optional[List[str]] = None,
    language: str = "",
    history_summary: str = "",
) -> Dict[str, Any]:
    return _build_prompt_assembler(
        base_prompt, question=question, mode=mode, extra_sections=extra_sections,
        system_extra=system_extra, names=names, route=route, language=language,
        history_summary=history_summary).render_parts()
