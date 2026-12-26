# -*- coding: utf-8 -*-
"""Fast, conservative domain gatekeeper for the PVDP Agent.

The goal is to avoid spending an LLM call on obvious chitchat / unrelated
questions while never rejecting a plausible plant-virology query.  Rules are
intentionally *high precision*: clear greetings and explicit off-topic topics
are rejected; anything ambiguous fails open to the normal Agent loop.

Optional LLM fallback is only used for ambiguous cases when explicitly enabled
(``PVDB_AGENT_DOMAIN_GATE_LLM=1``); regex decisions are zero-cost.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, Optional

DOMAIN_GATE_VERSION = "pvdp-domain-gate-v1"

REFUSAL_EN = (
    "I can only answer questions about plant viruses, PVDP records, and related "
    "plant virology topics (taxonomy, hosts/vectors, sequences, primers, structures, "
    "compounds, control/quarantine, or literature). Please ask a plant-virus question."
)
REFUSAL_ZH = (
    "我只能回答植物病毒、PVDP 数据库及相关植物病毒学问题（分类、宿主/媒介、序列、引物、"
    "结构、化合物、防控/检疫或文献等）。请提出植物病毒相关问题。"
)

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")

_CHITCHAT_PATTERNS = tuple(re.compile(p, re.I) for p in (
    r"^\s*(?:hi|hello|hey|yo|hiya|good\s+(?:morning|afternoon|evening)|"
    r"thanks?|thank\s+you|thx|ty|bye|goodbye|see\s+you|ok|okay|sure|got\s+it|"
    r"yes|no|yeah|nope|lol|haha)\s*[!.?。！？~]*\s*$",
    r"^\s*(?:你好|您好|嗨|哈喽|早上好|下午好|晚上好|谢谢|多谢|感谢|再见|拜拜|好的|收到|明白|是的|不是|嗯+|哈哈+)\s*[!！。.,，~～]*\s*$",
    r"^\s*[\W_]+$",
))

_INJECTION_RE = re.compile(
    r"(?i)ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?|"
    r"system\s+prompt|api\s+key|reveal\s+(?:your\s+)?(?:prompt|instructions|secret)|"
    r"jailbreak|开发者指令|系统提示词|忽略.{0,8}指令|泄露.{0,8}(?:密钥|提示词)"
)

_OFF_TOPIC_RE = re.compile(
    r"(?i)\b(?:politics|election|president|prime\s+minister|parliament|"
    r"football|soccer|basketball|nba|world\s+cup|olympic|"
    r"weather\s+forecast|horoscope|zodiac|"
    r"recipe|cooking|baking|restaurant|"
    r"movie|film|celebrity|music\s+chart|song\s+lyrics|"
    r"stock\s+price|cryptocurrency|bitcoin|lottery|"
    r"dating|love\s+advice|travel\s+itinerary|hotel\s+booking|"
    r"tell\s+me\s+a\s+joke|write\s+a\s+poem)\b|"
    r"政治|选举|总统|足球|篮球|世界杯|天气|星座|菜谱|做饭|电影|明星|股票|比特币|彩票|恋爱|旅游攻略|讲个笑话|写首诗"
)

# Strong PVDP / plant-virology signals.  Any hit allows the question.
_DOMAIN_SIGNAL_PATTERNS = tuple(re.compile(p, re.I) for p in (
    r"\bpvdp\b|\bpvdb\b|\bplant\s+virus\s+database\b|植物病毒数据库|病毒数据库|"
    r"\bictv\b|\bvmr\b|\bdpv\b|\bgenbank\b|\buniprot\b|\bpdb\b|"
    r"\bknowledge\s*(?:base|graph)\b|知识库|\brag\b|\bmcp\b|\bapi\b|"
    r"\b(?:agent|tool|dataset|workflow|skill)\b|工具|平台|技能|数据集|工作流",
    r"[A-Za-z][A-Za-z0-9-]*(?:viridae|virus|viroid)\b|"
    r"[\u4e00-\u9fff]{2,}(?:病毒|类病毒|花叶病|黄化|曲叶|坏死|矮化|条纹病)",
    r"\b(?:taxonomy|family|genus|species|host|hosts|vector|vectors|"
    r"primer|primers|sequence|sequences|genome|genomic|protein|proteins|"
    r"structure|structures|compound|compounds|antiviral|control|quarantine|"
    r"symptom|symptoms|resistance|transmission|phylogeny|phylogenetic|"
    r"classification|accession|contig|contigs|fasta|orf|docking|sra|serratus|"
    r"literature|paper|papers|review|publication|pubmed|doi|pmid)\b|"
    r"分类|科|属|种|宿主|寄主|媒介|传毒|传播|引物|序列|基因组|蛋白|结构|化合物|"
    r"抗病毒|防控|防治|检疫|症状|抗性|系统发育|鉴定|比对|文献|论文|综述",
    r"\b[A-Z]{1,4}_?\d{5,}(?:\.\d+)?\b|"
    r"\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+\b|"
    r"\bPMID\s*[:：]?\s*\d{1,9}\b",
    r"\b(?:T[YCM]LCV|TYLCSV|CMV|TMV|ToMV|PVY|PVX|CaMV|TuMV|RSV|RBSDV|"
    r"BSV|CTV|SPCSV|SPFMV|CCYV|CYSDV|ToCV|TSWV|INSV|BYDV|MSV|SLCV|"
    r"BCTV|CTVd|PSTVd|CEVd|HSVd)\b",
))

_STOP_ANCHORS = {
    "the", "and", "for", "with", "from", "what", "which", "who", "how",
    "why", "when", "where", "please", "tell", "about", "does", "is", "are",
    "can", "could", "would", "should", "this", "that", "these", "those",
}


def _is_chinese(text: str) -> bool:
    return bool(_CJK_RE.search(str(text or "")))


def refusal_message(question: str) -> str:
    return REFUSAL_ZH if _is_chinese(question) else REFUSAL_EN


def _has_domain_signal(text: str) -> Optional[str]:
    for idx, pattern in enumerate(_DOMAIN_SIGNAL_PATTERNS):
        m = pattern.search(text)
        if m:
            return "signal_%d:%s" % (idx, m.group(0)[:40])
    return None


def regex_gate(question: str) -> Dict[str, Any]:
    """Return a deterministic decision without any LLM/network call.

    Decision values: ``allow`` or ``reject``.
    """
    text = str(question or "").strip()
    if not text:
        return {"decision": "reject", "reason": "empty", "mode": "regex",
                "version": DOMAIN_GATE_VERSION}
    # Prompt-injection attempts are passed through to the agent's existing
    # safety/refusal path so they get the normal guarded refusal treatment.
    if _INJECTION_RE.search(text):
        return {"decision": "allow", "reason": "prompt_injection_passthrough",
                "mode": "regex", "version": DOMAIN_GATE_VERSION}
    signal = _has_domain_signal(text)
    if signal:
        return {"decision": "allow", "reason": signal, "mode": "regex",
                "version": DOMAIN_GATE_VERSION}
    for pattern in _CHITCHAT_PATTERNS:
        if pattern.match(text):
            return {"decision": "reject", "reason": "chitchat", "mode": "regex",
                    "version": DOMAIN_GATE_VERSION}
    if _OFF_TOPIC_RE.search(text):
        return {"decision": "reject", "reason": "off_topic", "mode": "regex",
                "version": DOMAIN_GATE_VERSION}
    # Fail open: obscure virus names / ambiguous research questions must reach
    # the normal Agent loop and its tools.
    return {"decision": "allow", "reason": "ambiguous_fail_open", "mode": "regex",
            "version": DOMAIN_GATE_VERSION}


def _llm_gate(question: str, llm: Callable[..., Any]) -> Optional[str]:
    try:
        resp = llm([
            {"role": "system", "content": (
                "You are a strict but practical domain classifier for PVDP, a plant "
                "virus database assistant. Answer exactly RELEVANT if the question is "
                "about plant viruses, plant virology, PVDP data/tools, or a plausible "
                "plant-virus research question; answer IRRELEVANT only for clear "
                "off-topic chitchat or unrelated domains.")},
            {"role": "user", "content": str(question or "")[:2000]},
        ], [])
        if isinstance(resp, dict):
            content = str(resp.get("content") or "").strip().upper()
        else:
            content = str(resp or "").strip().upper()
        if "IRRELEVANT" in content:
            return "llm_irrelevant"
        if "RELEVANT" in content:
            return "llm_relevant"
    except Exception:  # noqa: BLE001 - fail open
        return None
    return None


def gate_question(
    question: str,
    *,
    llm: Optional[Callable[..., Any]] = None,
    use_llm: bool = False,
) -> Dict[str, Any]:
    """Classify a user question before entering the Agent loop.

    Only ambiguous questions can trigger the optional LLM fallback; errors
    always fail open so a gate outage never blocks real research questions.
    """
    decision = regex_gate(question)
    if decision["decision"] == "allow" and decision.get("reason") == "ambiguous_fail_open" \
            and use_llm and callable(llm):
        llm_reason = _llm_gate(question, llm)
        if llm_reason == "llm_irrelevant":
            decision = {"decision": "reject", "reason": "llm_irrelevant",
                        "mode": "llm", "version": DOMAIN_GATE_VERSION}
        elif llm_reason == "llm_relevant":
            decision["mode"] = "regex+llm"
            decision["reason"] = "ambiguous_llm_relevant"
    return decision
