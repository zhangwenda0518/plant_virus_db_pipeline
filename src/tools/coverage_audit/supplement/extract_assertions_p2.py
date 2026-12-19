#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
src/tools/coverage_audit/supplement/extract_assertions_p2.py

P2 批次抽取：逻辑与 extract_assertions.py 相同，读写
src/tools/coverage_audit/out/deepseek_p2/，不碰既有 out/deepseek/ 结果。

把 DeepSeek Search 的结果抽成结构化候选断言。

输入：out/deepseek_p2/search_results.tsv
输出：out/deepseek_p2/extracted_assertions.tsv

流程：
  1. 按 (species, dimension) 分组，取 top-K 结果；
  2. 把 title/url/summary/snippet（以及可选 fetch 正文）交给 DeepSeek chat；
  3. 要求模型只返回有原文依据的 JSON 数组；
  4. 写入候选断言，附 source_url / quote / confidence。

用法：
  # 离线 mock
  python src/tools/coverage_audit/supplement/extract_assertions.py --mock

  # 真实调用（需要 DEEPSEEK_API_KEY）
  python src/tools/coverage_audit/supplement/extract_assertions.py \
      --model deepseek-chat --top-k 5

注意：
  - Search/Fetch 负责“找网页”，本脚本负责“把网页变成断言”。
  - 所有输出都是 candidate，必须复核后才能并入主库。
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[2].parent.parent
SRC = ROOT / "src/tools/coverage_audit" / "out" / "deepseek_p2" / "search_results.tsv"
OUT = ROOT / "src/tools/coverage_audit" / "out" / "deepseek_p2" / "extracted_assertions.tsv"
REJ = ROOT / "src/tools/coverage_audit" / "out" / "deepseek_p2" / "extracted_rejected.tsv"
CACHE = ROOT / "src/tools/coverage_audit" / "out" / "deepseek_p2" / "extract_cache"
CACHE.mkdir(parents=True, exist_ok=True)
TITLE_CACHE = CACHE / "title"
TITLE_CACHE.mkdir(parents=True, exist_ok=True)
CHAT_URL = "https://api.deepseek.com/chat/completions"
SEARCH_URL = "https://api.deepseek.com/v1/tools/search"
FETCH_URL = "https://api.deepseek.com/v1/tools/fetch"
QUEUE = ROOT / "src/tools/coverage_audit" / "out" / "deepseek_p2" / "needs_review.tsv"
URL_QUEUE = ROOT / "src/tools/coverage_audit" / "out" / "deepseek_p2" / "manual_url_queue.tsv"

DIM_RULES = {
    "host": "Extract plant host species (Latin binomial preferred). Include host status if stated (natural/experimental/wild/reservoir).",
    "vector": "Extract vector species or genus and transmission mode (persistent/non-persistent/mechanical/seed/etc.).",
    "detection": (
        "Extract ONLY reusable diagnostic assays (ELISA, RT-PCR, PCR, qPCR, LAMP, RPA, HDA, "
        "HTS/indexing, lateral flow, immunochromatographic strip, CRISPR/Cas detection, "
        "loop-mediated isothermal). Include the target gene/region and readout if stated. "
        "Do NOT extract routine molecular steps (cloning, RCA, sequencing workflow, "
        "primer design, transformation) as a detection method."
    ),
    "management": "Extract management strategy, resistance source/cultivar/gene, cross-protection, hygiene, or chemical control.",
    "genotype": "Extract genotype/strain/lineage names and reference accessions if stated.",
    "taxonomy": "Extract taxonomy (family/genus/species) only if stated.",
}

# detection 维度必须是“可复用的诊断 assay”，否则只是分子操作流程
DIAG_RE = re.compile(
    r"\b(ELISA|DAS-ELISA|TAS-ELISA|PCR|RT-PCR|qPCR|real-time PCR|LAMP|RT-LAMP|RPA|"
    r"HDA|NASBA|LFD|lateral flow|immunochromatograph\w*|CRISPR|Cas\d+|RCA\b|"
    r"high-throughput sequencing|HTS|small RNA|Luminex|microarray|biosensor|"
    r"serolog\w+|immunoassay|bioassay|indicator plant|graft\w* index\w*)\b",
    re.I)
# 卫星分子没有独立寄主/介体，必须通过辅助病毒
SATELLITE_RE = re.compile(r"\b(alphasatellite|betasatellite|deltasatellite|satellite)\b", re.I)
STOP = {"the", "a", "an", "of", "and", "or", "in", "on", "for", "with", "to", "by",
        "is", "are", "was", "were", "be", "as", "at", "from", "that", "this", "its",
        "host", "hosts", "natural", "experimental", "wild", "reservoir", "reported",
        "first", "new", "novel", "associated", "using", "based", "via"}


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_api_key() -> str:
    """DEEPSEEK_API_KEY 优先；未设置时从 src/knowledge/symptom_harvest/harvest_symptoms.py
    的 DEFAULT_KEY 读取。密钥只在本进程内使用，绝不打印到日志。"""
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if key:
        return key
    p = ROOT / "src/knowledge/symptom_harvest" / "harvest_symptoms.py"
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    m = re.search(r"^DEFAULT_KEY\s*=\s*['\"]([^'\"]+)['\"]", text, re.M)
    return m.group(1).strip() if m else ""


def _utf8_console() -> None:
    """Windows 默认 GBK 控制台遇到非 GBK 字符会直接抛 UnicodeEncodeError。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def http_get_json(url: str, timeout: int = 30) -> dict:
    req = urllib.request.Request(
        url, headers={"User-Agent": "plant-virus-db-extract/1.0"}, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def http_json(url: str, payload: dict, api_key: str, timeout: int = 120) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "plant-virus-db-extract/1.0",
        }, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def load_rows() -> list[dict]:
    if not SRC.exists():
        raise SystemExit(f"missing {SRC}; run deepseek_search.py first")
    with open(SRC, encoding="utf-8", errors="replace", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def build_prompt(species: str, dim: str, rows: list[dict], aliases: set[str] | None = None,
                 emphasize: bool = False) -> list[dict]:
    sources = []
    for i, r in enumerate(rows, 1):
        item = {
            "n": i,
            "title": r.get("title", ""),
            "url": r.get("url", ""),
            "summary": r.get("summary", ""),
            "snippet": r.get("snippet", ""),
            "date": r.get("date", ""),
            "authority": r.get("authority", ""),
        }
        fp = (r.get("fetch_path") or "").strip()
        if fp:
            p = ROOT / fp
            if p.exists():
                item["content"] = p.read_text(encoding="utf-8", errors="replace")[:4000]
        sources.append(item)

    system = (
        "You are a strict fact extractor for a plant virus database. "
        "Return ONLY a JSON object: {\"assertions\": [...]}. "
        "Each assertion must be explicitly supported by the provided sources. "
        "Never infer or invent. If nothing is supported, return {\"assertions\": []}. "
        "For every assertion include: value, evidence_type "
        "(database|literature|review|experimental|field), quote (<=300 chars), "
        "source_url, confidence (high|medium|low), and species_stated "
        "(the exact virus name the quote is about).\n"
        "ENTITY RULES (hard requirements, these override recall):\n"
        "1. Only extract a fact for the target species if the source explicitly names "
        "that species, one of its listed synonyms, or a standard abbreviation of it "
        "(e.g. SLCMV for Sri Lankan cassava mosaic virus). Abbreviations are acceptable "
        "when the source makes them unambiguous.\n"
        "2. If the source discusses a DIFFERENT virus (a helper virus, a betasatellite's "
        "helper begomovirus, a related strain, or a sibling species), do NOT transfer its "
        "facts to the target. Return nothing for that source.\n"
        "3. Never complete or repair a truncated taxon name. If the source says "
        "\"G. annumalum\" or a fragment, either quote it verbatim with confidence=low or skip it.\n"
        "4. quote must be copied verbatim from the source text, not paraphrased.\n"
        "5. confidence reflects source support only; a high-authority site that discusses "
        "another virus is still not evidence for this species.\n"
        "6. value must be fully supported by quote. Never add detail that comes from the "
        "title or summary but is absent from the quote you return; if the quote is incomplete, "
        "pick a longer quote instead of enriching the value.\n"
        "7. For dimension=detection, extract only reusable diagnostic assays. Cloning, RCA, "
        "sequencing workflow, primer design and transformation are NOT detection methods.\n"
        "8. Betasatellites/alphasatellites have no host or vector of their own: any host "
        "or vector you report for a satellite belongs to its helper virus. Say so in "
        "species_stated and keep confidence at most medium.\n"
        "9. STRUCTURED FIELDS (required when applicable, empty string otherwise):\n"
        "   host: taxon = the host as a bare Latin binomial ('Gossypium somalense'; keep "
        "'var.'/'subsp.' if the source states it, no authority names), host_status = "
        "natural|experimental|wild|reservoir|unknown.\n"
        "   vector: vector_taxon = the vector as a bare Latin binomial or genus "
        "('Bemisia tabaci'), transmission_mode = persistent|semipersistent|non-persistent|"
        "mechanical|seed|unknown.\n"
        "   detection: method = the assay acronym/name ('RT-LAMP'), target_gene = the gene or "
        "region targeted ('CP', 'AC1', 'AV1') if stated, param = the key parameters "
        "('60 min, 6 primers, visual colour change') if stated.\n"
        "   management: strategy = one of resistance|cross-protection|hygiene|vector control|"
        "chemical control|quarantine|roguing|other.\n"
        "10. taxon/vector_taxon must come from the quote, never from the species name itself."
    )
    if emphasize:
        # P2-16：审计发现 87% 的新增行没有 transmission_mode、16.5% 没有 host。
        # 根因是 prompt 只在对应维度强调字段，而 host 类文献里"介体+传播方式"常与
        # 寄主信息同句出现（"transmitted by Bemisia tabaci in a persistent manner"），
        # 抽取时被当成跑题信息丢掉。这里把跨维度的伴随字段写成硬要求。
        system += (
            "\n11. COMPANION FIELDS (fill these even when they are not the current "
            "dimension; this is the most common loss in this corpus):\n"
            "   - dimension=host: if the quote also names a vector and/or a transmission "
            "mode, fill vector_taxon and transmission_mode as well. Host records such as "
            "\"X is transmitted by Bemisia tabaci in a persistent manner\" must produce "
            "taxon + vector_taxon + transmission_mode.\n"
            "   - dimension=vector: if the quote also names a host plant, fill taxon and "
            "host_status.\n"
            "   - dimension=detection: also fill transmission_mode/host taxon when the "
            "assay paragraph states them.\n"
            "   - Never leave transmission_mode empty when the quote states persistent, "
            "semipersistent, non-persistent, mechanical, seed or graft transmission.\n"
            "   - If the value names several hosts/vectors, put the first one in "
            "taxon/vector_taxon and list the rest verbatim inside value.\n"
            "12. VALUE SHAPE: for host/vector dimensions, start value with the vector or "
            "host name and the transmission wording exactly as the source phrases it."
        )
    user = (
        f"Species: {species}\nDimension: {dim}\n"
        f"Known synonyms/abbreviations of the target: "
        f"{sorted(aliases) if aliases else '(none provided)'}\n"
        f"Rule: {DIM_RULES.get(dim, 'Extract relevant facts only.')}\n"
        f"Sources (JSON):\n{json.dumps(sources, ensure_ascii=False)}\n\n"
        "Return JSON only."
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def mock_extract(species: str, dim: str, rows: list[dict]) -> dict:
    return {"assertions": [{
        "value": f"MOCK_{dim}",
        "evidence_type": "database",
        "quote": f"Mock quote for {species} {dim}.",
        "source_url": rows[0].get("url", "https://example.org/mock") if rows else "",
        "confidence": "low",
    }]}


def parse_json(text: str) -> dict:
    text = (text or "").strip()
    # tolerate ```json fences
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if m:
        text = m.group(1)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # last resort: find first {...}
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            return json.loads(m.group(0))
        raise


def acronyms(name: str) -> set[str]:
    """从通用名推缩写：Sri Lankan cassava mosaic virus -> SLCMV。"""
    if not name:
        return set()
    stop = {"of", "the", "and", "in", "for", "a", "an", "to", "on", "with", "s"}
    words = re.findall(r"[A-Za-z]+", name)
    letters = [w[0].upper() for w in words if w.lower() not in stop]
    out = set()
    if 3 <= len(letters) <= 8:
        out.add("".join(letters))
    if 2 <= len(letters) <= 8:
        out.add("".join(letters[:6]))
    return out


def value_cover(value: str, quote: str) -> float:
    """value 的内容词有多少比例能在 quote 里找到（1.0 = 完全由引文支撑）。"""
    toks = [t for t in re.findall(r"[a-z0-9\u4e00-\u9fff][a-z0-9\-\.\u4e00-\u9fff]*",
                                  (value or "").lower()) if len(t) >= 3 and t not in STOP]
    if not toks:
        return 1.0
    q = (quote or "").lower()
    hit = sum(1 for t in toks if t in q)
    return hit / len(toks)


def is_diagnostic(value: str) -> bool:
    return bool(DIAG_RE.search(value or ""))


def is_satellite(species: str) -> bool:
    return bool(SATELLITE_RE.search(species or ""))


AUTHORITY_RE = re.compile(r"\s+(?:ex|emend\.?|comb\.?\s*nov\.?|nom\.?\s*cons\.?)\b.*$", re.I)
METHOD_MAP = {
    "rt-pcr": "rt-pcr", "reversetranscriptionpcr": "rt-pcr", "reverse transcription pcr": "rt-pcr",
    "pcr": "pcr", "conventionalpcr": "pcr",
    "qpcr": "qpcr", "real-timepcr": "qpcr", "realtime pcr": "qpcr", "real time pcr": "qpcr",
    "quantitativepcr": "qpcr", "sybr": "qpcr", "taqman": "qpcr",
    "lamp": "lamp", "loop-mediatedisothermalamplification": "lamp",
    "rt-lamp": "rt-lamp", "reversetranscriptionlamp": "rt-lamp",
    "rpa": "rpa", "recombinasepolymeraseamplification": "rpa",
    "hda": "hda", "nasba": "nasba",
    "elisa": "elisa", "das-elisa": "das-elisa", "tas-elisa": "tas-elisa",
    "lateralflow": "lateral-flow", "lfd": "lateral-flow", "immunochromatographic": "lateral-flow",
    "hts": "hts", "high-throughputsequencing": "hts", "smallrna": "small-rna",
}
GENE_RE = re.compile(
    r"\b(CP|coat protein|AV1|AC1|AC2|AC3|AC4|AV2|BC1|BV1|Rep|RepA|MP|movement protein|"
    r"N|nucleocapsid|P3|P4|P0|P1|P2|NIa|NIb|VPg|RdRp|ORF\d?|UTR|3'UTR|5'UTR|"
    r"\d+\s*nt|\d+\s*bp)\b", re.I)
PRIMER_RE = re.compile(r"\b(\d{1,2}\s*(?:primers?|oligos?)|primer pair|F\d?/R\d?|"
                       r"[ACGT]{15,})\b", re.I)


def norm_taxon(text: str) -> str:
    """把学名归一化成可比较的主键：去作者名、去多余空白、小写。"""
    t = (text or "").strip()
    t = AUTHORITY_RE.sub("", t)
    t = re.sub(r"\([^)]*\)", " ", t)
    t = re.sub(r"[^A-Za-z\.\s\-]", " ", t)
    t = re.sub(r"\s+", " ", t).strip().lower()
    # 至少要有属名+种加词才算一个可用学名
    return t if len(t.split()) >= 2 else ""


def norm_method(text: str) -> str:
    t = re.sub(r"[^a-z0-9\- ]", "", (text or "").lower()).strip()
    return METHOD_MAP.get(t, METHOD_MAP.get(t.replace(" ", ""), t))


def norm_mode(text: str) -> str:
    t = (text or "").lower()
    if "semi" in t:
        return "semipersistent"
    if "non-persist" in t or "nonpersist" in t:
        return "non-persistent"
    if "persist" in t:
        return "persistent"
    if "mechanic" in t or "contact" in t:
        return "mechanical"
    if "seed" in t or "pollen" in t:
        return "seed"
    return ""


def detection_strength(value: str, quote: str, target_gene: str, param: str) -> str:
    """detection 断言的可复用程度：有靶标/引物/参数才是可直接抄进实验方案的 assay。"""
    blob = f"{value} {quote} {target_gene} {param}"
    if target_gene or "primer" in blob.lower():
        return "targeted"
    if GENE_RE.search(blob) or PRIMER_RE.search(blob):
        return "targeted"
    if param.strip():
        return "parameterized"
    return "weak"


def resolve_pubmed(url: str, fetch_path: str, hint: str) -> tuple[str, str]:
    """PubMed 检索结果页 -> 单篇文章 URL。返回 (url, 解析状态)。"""
    if "pubmed.ncbi.nlm.nih.gov" not in (url or ""):
        return url, ""
    # 已经是文章页
    if re.search(r"pubmed\.ncbi\.nlm\.nih\.gov/\d{6,9}", url):
        return url, "already"
    p = (ROOT / fetch_path) if fetch_path else None
    if not p or not p.exists():
        return url, "unresolved"
    text = p.read_text(encoding="utf-8", errors="replace")
    hits: list[tuple[int, str]] = []
    for m in re.finditer(r"(?:/pubmed/)(\d{6,9})|(?:PMID[\\: \-]{0,3})(\d{6,9})", text):
        pmid = m.group(1) or m.group(2)
        if pmid and all(pmid != h[1] for h in hits):
            hits.append((m.start(), pmid))
    if not hits:
        return url, "unresolved"
    if len(hits) == 1:
        return f"https://pubmed.ncbi.nlm.nih.gov/{hits[0][1]}/", "single"
    # 多篇时用物种词就近匹配；匹配不到就保持检索页 URL（宁可待核，也不塞错 PMID）
    toks = [t for t in re.findall(r"[a-z]{5,}", (hint or "").lower())
            if t not in {"virus", "begomovirus", "satellite", "detection", "assay"}]
    best = None
    for pos, pmid in hits:
        window = text[max(0, pos - 600): pos + 600].lower()
        score = sum(1 for t in toks if t in window)
        if score and (best is None or score > best[0]):
            best = (score, pmid)
    if best:
        return f"https://pubmed.ncbi.nlm.nih.gov/{best[1]}/", "matched"
    return url, "unresolved"


SITE_SUFFIX = re.compile(
    r"\s*[-|]\s*(PubMed|NCBI|Semantic Scholar|Wiley Online Library|MDPI|Frontiers|"
    r"SpringerLink|ScienceDirect|Taylor & Francis|Annual Reviews|Nature)\s*$", re.I)


def _title_tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{5,}", (text or "").lower())
            if w not in {"virus", "viruses", "detection", "infected", "infection",
                         "plant", "plants", "using", "based", "study", "first",
                         "report", "novel", "associated", "sequence", "genome"}}


def research_title(title: str, api_key: str, timeout: int = 60) -> tuple[str, str]:
    """用论文标题精确再搜一次，拿 canonical PubMed 文章页。

    返回 (url, status)：url 为空表示没搞定，status 说明原因，供人工队列使用。
    结果落盘到 extract_cache/title/，重跑不重复计费。
    """
    t = SITE_SUFFIX.sub("", title or "").strip()
    t = re.sub(r"\s+", " ", t)[:128]
    if len(t) < 25:
        return "", "title_too_short"
    key = hashlib.sha1(("title::" + t).encode()).hexdigest()
    cp = TITLE_CACHE / f"{key}.json"
    if cp.exists():
        d = json.loads(cp.read_text(encoding="utf-8"))
        return d.get("url", ""), d.get("status", "")
    status, url = "no_canonical_hit", ""
    try:
        q = f'"{t}" site:pubmed.ncbi.nlm.nih.gov'
        resp = http_json(SEARCH_URL, {"query": q, "count": 5}, api_key, timeout=timeout)
        items = resp.get("results") or resp.get("data") or []
        want = _title_tokens(t)
        best = (0.0, "")
        for it in items:
            u = str(it.get("url", ""))
            m = re.search(r"pubmed\.ncbi\.nlm\.nih\.gov/(\d{6,9})/?$", u)
            if not m:
                continue
            got = _title_tokens(str(it.get("title", "")))
            if not want or not got:
                continue
            overlap = len(want & got) / len(want)
            if overlap > best[0]:
                best = (overlap, u)
        if best[0] >= 0.6:
            url, status = best[1], "title_match"
        elif best[0] > 0:
            status = f"title_weak_{best[0]:.2f}"
    except Exception as e:  # noqa: BLE001
        status = f"search_error:{type(e).__name__}"
    cp.write_text(json.dumps({"title": t, "url": url, "status": status},
                             ensure_ascii=False, indent=2), encoding="utf-8")
    return url, status


SEARCH_PAGE_TITLE = re.compile(r"search results|search page|pubmed - search", re.I)


def is_title_usable(title: str) -> bool:
    t = (title or "").strip()
    return bool(t) and len(t) >= 25 and not SEARCH_PAGE_TITLE.search(t)


def research_phrase(quote: str, species: str, api_key: str,
                    timeout: int = 60, max_fetch: int = 3) -> tuple[str, str]:
    """没有可用标题时的退路：拿引文里的原文短语再搜一次，抓回文章页并核对物种词。"""
    words = re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", quote or "")[:14]
    phrase = " ".join(words)[:120]
    if len(words) < 5:
        return "", "quote_too_short"
    key = hashlib.sha1(("phrase::" + phrase).encode()).hexdigest()
    cp = TITLE_CACHE / f"{key}.json"
    if cp.exists():
        d = json.loads(cp.read_text(encoding="utf-8"))
        return d.get("url", ""), d.get("status", "")
    status, url = "no_canonical_hit", ""
    try:
        resp = http_json(SEARCH_URL, {"query": f'"{phrase}"', "count": 5},
                         api_key, timeout=timeout)
        items = resp.get("results") or resp.get("data") or []
        want = _title_tokens(species) | {a.lower() for a in acronyms(species)}
        for it in items[:max_fetch]:
            u = str(it.get("url", ""))
            m = re.search(r"pubmed\.ncbi\.nlm\.nih\.gov/(\d{6,9})/?$", u)
            if not m:
                continue
            try:
                fr = http_json(FETCH_URL, {"url": u}, api_key, timeout=timeout)
                text = str(fr.get("content") or fr.get("markdown") or "").lower()
            except Exception:  # noqa: BLE001
                continue
            if want and any(t in text for t in want):
                url, status = u, "phrase_match"
                break
    except Exception as e:  # noqa: BLE001
        status = f"search_error:{type(e).__name__}"
    cp.write_text(json.dumps({"phrase": phrase, "url": url, "status": status},
                             ensure_ascii=False, indent=2), encoding="utf-8")
    return url, status


DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"'<>,;)]+")
IDCONV = "https://www.ncbi.nlm.nih.gov/pmc/utils/idconv/v1.0/?ids={}&format=json"


def resolve_via_doi(text: str, timeout: int = 30) -> tuple[str, str]:
    """从摘要/引文里抽 DOI，再问 NCBI ID Converter 换 PMID；两者都失败就退回 doi.org 链接。"""
    m = DOI_RE.search(text or "")
    if not m:
        return "", "no_doi"
    doi = m.group(0).rstrip(".").lower()
    key = hashlib.sha1(("doi::" + doi).encode()).hexdigest()
    cp = TITLE_CACHE / f"{key}.json"
    if cp.exists():
        d = json.loads(cp.read_text(encoding="utf-8"))
        return d.get("url", ""), d.get("status", "")
    url, status = f"https://doi.org/{doi}", "doi_only"
    try:
        j = http_get_json(IDCONV.format(quote(doi)), timeout=timeout)
        recs = (j.get("records") or [{}])[0]
        pmid = str(recs.get("pmid") or "")
        if pmid.isdigit():
            url, status = f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/", "doi_pmid"
    except Exception:  # noqa: BLE001
        pass
    cp.write_text(json.dumps({"doi": doi, "url": url, "status": status},
                             ensure_ascii=False, indent=2), encoding="utf-8")
    return url, status


def fact_identity(r: dict) -> tuple:
    """一条断言的结构化身份：身份相同即同一事实，可跨来源合并互证。"""
    dim = r.get("dimension", "")
    if dim == "host" and r.get("taxon"):
        return ("host", r["taxon"])
    if dim == "vector" and r.get("vector_taxon"):
        return ("vector", r["vector_taxon"], r.get("transmission_mode") or "")
    if dim == "detection" and r.get("method"):
        return ("detection", r["method"], (r.get("target_gene") or "").lower())
    if dim == "management" and r.get("strategy"):
        return ("management", r["strategy"],
                re.sub(r"\W+", " ", (r.get("value") or "").lower())[:60])
    return (dim, re.sub(r"\s+", " ", (r.get("value") or "").lower()).strip()[:80])


def fact_type_of(r: dict) -> str:
    dim = r.get("dimension", "")
    if dim == "host":
        return "host_taxon"
    if dim == "vector":
        return "transmission" if r.get("transmission_mode") else "vector_taxon"
    if dim == "detection":
        return "assay"
    if dim == "genotype":
        # 修复：此前 genotype 落到默认分支被标成 management（541 条）
        return "genotype"
    return "management"


def load_synonyms() -> dict[str, set[str]]:
    """ICTV 名 -> 该物种在 NCBI 下的全部别名（用于校验断言是否真的在讲这个物种）。"""
    out: dict[str, set[str]] = {}

    alias_path = ROOT / "data" / "site" / "species_aliases.tsv"
    if alias_path.exists():
        with open(alias_path, encoding="utf-8", errors="replace", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                ictv = (row.get("ictv_name") or "").strip().lower()
                if not ictv:
                    continue
                names = out.setdefault(ictv, set())
                for n in (row.get("ncbi_names") or "").split(";"):
                    n = re.sub(r"\[[^\]]*\]", "", n).strip().lower()
                    if len(n) > 6:
                        names.add(n)
                        names |= {a.lower() for a in acronyms(n)}
                for a in (row.get("abbreviations") or "").split(";"):
                    a = a.strip().lower()
                    if 2 < len(a) <= 12:
                        names.add(a)

    path = ROOT / "data" / "site" / "species_crosswalk.tsv"
    if path.exists():
        with open(path, encoding="utf-8", errors="replace", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                ictv = (row.get("ictv_name") or "").strip().lower()
                if not ictv:
                    continue
                names = out.setdefault(ictv, set())
                for n in (row.get("ncbi_names") or "").split(";"):
                    n = re.sub(r"\[[^\]]*\]", "", n).strip().lower()
                    if len(n) > 6:
                        names.add(n)
                        names |= {a.lower() for a in acronyms(n)}
    return out


def species_mention(text: str, species: str, syns: set[str]) -> str:
    """判断文本是否点名了目标物种；返回 quote/title 命中与否的标记。"""
    t = (text or "").lower()
    if not t:
        return "none"
    if species.lower() in t:
        return "hit"
    for s in syns:
        if s and s in t:
            return "hit"
    # 兜底：属名 + 种加词同时出现
    toks = [x for x in species.lower().split() if len(x) > 3]
    if toks and all(x in t for x in toks):
        return "hit"
    return "none"


def struct_gap_of(rec: dict) -> bool:
    """该断言是否缺结构化学名（host 无 taxon / vector 无 vector_taxon）。"""
    flag = rec.get("struct_gap")
    if flag in ("yes", "no"):
        return flag == "yes"
    return rec.get("struct_check") in ("missing_taxon", "missing_vector")


def select_facts(rows: list[dict], allow_unstructured: bool = False
                 ) -> tuple[list[dict], int]:
    """facts_structured 的门禁。

    默认保持旧行为：host 无 taxon、vector 无 vector_taxon 一律不进 facts 表。
    allow_unstructured=True 时放行这些断言（它们本来就被标成 need_review，
    review_reasons 里有 no_structured_taxon/no_structured_vector），返回放宽条数。
    detection 仍要求 targeted：非 targeted 的检测法是可复用性不足，不是字段缺失。
    """
    facts: list[dict] = []
    relaxed = 0
    for r in rows:
        gap = struct_gap_of(r)
        if gap and not allow_unstructured:
            continue
        if r.get("dimension") == "detection" and r.get("detection_strength") != "targeted":
            continue
        if gap:
            relaxed += 1
        facts.append(r)
    return facts, relaxed


def main():
    _utf8_console()
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=os.environ.get("DEEPSEEK_MODEL", "deepseek-chat"))
    ap.add_argument("--top-k", type=int, default=5)
    ap.add_argument("--min-rerank", type=float, default=1.0,
                    help="drop search hits below this rerank score before prompting "
                         "(0.5 keeps too much noise: only 1/192 hits scored >=1.5)")
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--workers", type=int, default=6, help="parallel chat calls")
    ap.add_argument("--no-title-research", action="store_true",
                    help="don't re-search PubMed by paper title for unresolved URLs")
    ap.add_argument("--emphasize-fields", action="store_true",
                    help="prompt 里追加 host<->vector 伴随字段硬要求（默认关闭以保持旧行为）")
    ap.add_argument("--allow-unstructured-facts", action="store_true",
                    help="结构化字段缺失的断言也写进 facts_structured.tsv（仍标 need_review）")
    ap.add_argument("--out-dir", default="",
                    help="输出目录（默认 src/tools/coverage_audit/out/deepseek_p2）；回放验证不覆盖基线")
    ap.add_argument("--replay-only", action="store_true",
                    help="只用本地 extract_cache 回放，缓存缺失即失败（不联网、不计费）")
    args = ap.parse_args()

    global OUT, REJ, QUEUE, URL_QUEUE
    if args.out_dir:
        base = Path(args.out_dir)
        base = base if base.is_absolute() else ROOT / base
        base.mkdir(parents=True, exist_ok=True)
        OUT = base / "extracted_assertions.tsv"
        REJ = base / "extracted_rejected.tsv"
        QUEUE = base / "needs_review.tsv"
        URL_QUEUE = base / "manual_url_queue.tsv"
        print(f"[out] {base}")

    rows = load_rows()
    syns = load_synonyms()
    groups = defaultdict(list)
    dropped = 0
    for r in rows:
        try:
            score = float(r.get("rerank_score") or 0)
        except ValueError:
            score = 0.0
        if score < args.min_rerank:
            dropped += 1
            continue
        groups[(r.get("species", ""), r.get("dimension", ""))].append(r)
    print(f"[groups] {len(groups)} from {len(rows)} search rows "
          f"(dropped {dropped} below rerank {args.min_rerank})")

    api_key = load_api_key()
    if args.replay_only:
        api_key = ""  # 回放验证：强制离线，任何缓存缺失都会显式失败
    if not args.mock and not args.replay_only and not api_key:
        raise SystemExit("DEEPSEEK_API_KEY is not set; use --mock or --replay-only "
                         "for offline test")

    out = []
    rej_all = []
    work = list(groups.items())

    # url -> 已抓取的 markdown，供 PubMed 检索页解析到文章页
    row_fetch: dict[str, str] = {}
    row_title: dict[str, str] = {}
    row_cite: dict[str, str] = {}
    row_meta: dict[str, tuple] = {}
    for r in rows:
        u = (r.get("url") or "").split("#")[0]
        if u and (r.get("fetch_path") or ""):
            row_fetch.setdefault(u, r["fetch_path"])
        if u and (r.get("title") or ""):
            row_title.setdefault(u, r["title"])
        if u:
            blob = f'{r.get("summary") or ""} {r.get("snippet") or ""}'.strip()
            if blob:
                row_cite.setdefault(u, blob)
            try:
                rr = float(r.get("rerank_score") or 0)
            except ValueError:
                rr = 0.0
            try:
                au = int(r.get("authority") or -1)
            except ValueError:
                au = -1
            prev = row_meta.get(u)
            if prev is None or rr > prev[0]:
                row_meta[u] = (rr, au, r.get("title") or "")

    def run_group(item_):
        (species, dim), rs = item_
        rs = sorted(rs, key=lambda x: float(x.get("rerank_score") or 0), reverse=True)[: args.top_k]
        species_set = syns.get(species.lower(), set())
        messages = build_prompt(species, dim, rs, species_set,
                                emphasize=args.emphasize_fields)
        key = hashlib.sha1(json.dumps([species, dim, messages], sort_keys=True,
                                      ensure_ascii=False).encode()).hexdigest()
        cache_path = CACHE / f"{key}.json"

        if cache_path.exists() and not args.refresh:
            doc = json.loads(cache_path.read_text(encoding="utf-8"))
        elif args.mock:
            doc = mock_extract(species, dim, rs)
        elif args.replay_only:
            # 回放模式：缓存缺失直接失败，绝不偷偷联网计费
            raise RuntimeError(f"cache miss in --replay-only: {species} / {dim}")
        else:
            payload = {
                "model": args.model,
                "messages": messages,
                "temperature": 0,
                "response_format": {"type": "json_object"},
            }
            try:
                resp = http_json(CHAT_URL, payload, api_key)
                content = resp["choices"][0]["message"]["content"]
                doc = parse_json(content)
                cache_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2),
                                      encoding="utf-8")
                time.sleep(0.3)
            except Exception as e:  # noqa: BLE001
                print(f"[err] {species} {dim}: {e}", flush=True)
                return []

        rows_out = []
        rejected = []
        satellite = is_satellite(species)
        for a in doc.get("assertions", []):
            # 模型实际返回的是按维度嵌套的对象（{"host": {...}} / {"vector": {...}} /
            # {"detection": {...}}），先摊平；曾因只读顶层键导致 66/66 条 vector 全丢。
            if isinstance(a, dict):
                for key in ("host", "vector", "detection", "management", "resistance",
                            "genotype", "taxonomy"):
                    sub = a.get(key)
                    if isinstance(sub, dict):
                        for sk, sv in sub.items():
                            a.setdefault(sk, sv)
            quote_full = str(a.get("quote", ""))
            quote = quote_full[:500]
            value = str(a.get("value", ""))[:500]
            url = str(a.get("source_url", ""))[:500]
            conf = str(a.get("confidence", ""))[:20]
            rec = {
                "species": species,
                "dimension": dim,
                "value": value,
                "evidence_type": str(a.get("evidence_type", ""))[:40],
                "quote": quote,
                "source_url": url,
                "confidence": conf,
                # 自动核对：引文里到底有没有点名这个物种（"none" 必须人工复核）
                "species_in_quote": species_mention(quote_full, species, species_set),
                "species_stated": str(a.get("species_stated", ""))[:120],
                "requires_helper": "yes" if satellite else "no",
                "attribution": "direct",
                "model": args.model,
                "extracted_at": now_utc(),
                # 结构化字段：让下游能直接把事实写进 hosts / vectors / primer 表，
                # 不必再解析自然语言 value
                "taxon": norm_taxon(str(a.get("taxon", ""))),
                "host_status": str(a.get("host_status", "") or "unknown").lower()[:20],
                "vector_taxon": norm_taxon(str(a.get("vector_taxon", ""))),
                "transmission_mode": norm_mode(str(a.get("transmission_mode", ""))),
                "method": norm_method(str(a.get("method", ""))) or "",
                "target_gene": str(a.get("target_gene", ""))[:40],
                "param": str(a.get("param", ""))[:200],
                "strategy": str(a.get("strategy", ""))[:40],
            }
            # 结构化字段必须出自引文，模型自己脑补的学名直接清空
            ql = quote_full.lower()
            for fld in ("taxon", "vector_taxon"):
                if rec[fld] and rec[fld] not in ql:
                    gs = rec[fld].split()
                    if len(gs) >= 2 and gs[0] in ql and gs[1] in ql:
                        continue
                    rec[fld] = ""
            if rec["host_status"] not in ("natural", "experimental", "wild", "reservoir",
                                          "unknown", ""):
                rec["host_status"] = "unknown"

            # 检查 1：value 是否真的由 quote 支撑
            cover = value_cover(value, quote_full)
            rec["value_cover"] = f"{cover:.2f}"
            rec["value_in_quote"] = ("pass" if cover >= 0.6
                                     else "partial" if cover >= 0.35 else "fail")
            # 检查 2：detection 必须是可复用诊断 assay；再细分是否带靶标/引物/参数
            rec["dim_check"] = "pass"
            rec["detection_strength"] = ""
            if dim == "detection":
                if not is_diagnostic(value):
                    rec["dim_check"] = "fail"
                else:
                    rec["detection_strength"] = detection_strength(
                        value, quote_full, rec["target_gene"], rec["param"])
            # 检查 2b：host/vector 必须有结构化学名，否则下游无法写入 hosts/vectors 表
            rec["struct_check"] = "pass"
            if dim == "host" and not rec["taxon"]:
                rec["struct_check"] = "missing_taxon"
            if dim == "vector" and not rec["vector_taxon"]:
                rec["struct_check"] = "missing_vector"
            # 检查 3：卫星分子没有独立寄主/介体
            if satellite and dim in ("host", "vector"):
                rec["attribution"] = "helper_virus"
                if conf == "high":
                    rec["confidence"] = "medium"
            # 检查 4：PubMed 检索页 -> 文章页
            fetch_path = (row_fetch.get(url.split("#")[0]) or "")
            resolved, how = resolve_pubmed(
                url, fetch_path, f'{species} {rec["species_stated"]}')
            rec["source_url"] = re.sub(r"#\d+$", "", resolved)
            rec["url_resolved"] = how
            rr, au, ttl = row_meta.get(url.split("#")[0], (0.0, -1, ""))
            rec["rerank"] = rr
            rec["authority"] = au
            rec["source_title"] = ttl[:200]

            if rec["value_in_quote"] == "fail":
                rec["reject_reason"] = "value_not_in_quote"
                rejected.append(rec)
                continue
            if rec["dim_check"] == "fail":
                rec["reject_reason"] = "not_a_diagnostic_assay"
                rejected.append(rec)
                continue
            rows_out.append(rec)
        # 缩写回填：species_stated 里常带标准缩写（SLCMV / ToLCJoV），用它们再核一次
        abbrevs: set[str] = set()
        for rec in rows_out + rejected:
            st = rec.get("species_stated") or ""
            for m in re.finditer(r"\(([A-Z][A-Za-z0-9\-]{2,12})\)", st):
                abbrevs.add(m.group(1))
            for nm in re.split(r"[;/,]| and ", st):
                abbrevs |= acronyms(nm)
        for rec in rows_out + rejected:
            if rec["species_in_quote"] == "none" and abbrevs:
                ql = rec["quote"].lower()
                if any(ab.lower() in ql for ab in abbrevs if len(ab) >= 3):
                    rec["species_in_quote"] = "hit_abbrev"
        return rows_out, rejected

    if args.workers > 1 and not args.mock:
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            for i, (kept, rej) in enumerate(ex.map(run_group, work), 1):
                out.extend(kept)
                rej_all.extend(rej)
                if i % 50 == 0 or i == len(work):
                    print(f"[{i}/{len(work)}] groups done", flush=True)
    else:
        for i, item_ in enumerate(work, 1):
            kept, rej = run_group(item_)
            out.extend(kept)
            rej_all.extend(rej)
            if i % 50 == 0 or i == len(work):
                print(f"[{i}/{len(work)}] groups done", flush=True)

    # 去重：结构化身份相同即视为同一事实，跨来源合并并记录互证条数
    seen: dict[tuple, dict] = {}
    deduped: list[dict] = []
    for r in out:
        k = (r["species"],) + fact_identity(r)
        if k in seen:
            prev = seen[k]
            prev["corroboration"] = int(prev.get("corroboration") or 1) + 1
            srcs = [s for s in (prev.get("sources") or "").split(";") if s]
            if r["source_url"] and r["source_url"] not in srcs:
                srcs.append(r["source_url"])
            prev["sources"] = ";".join(srcs[:8])
            # 冲突信号：同一事实两种一致的解释（例如 host_status 不同）先标出来
            if (r.get("host_status") and prev.get("host_status")
                    and r["host_status"] != prev["host_status"]
                    and "unknown" not in (r["host_status"], prev["host_status"])):
                prev["attribution"] = "status_conflict"
            continue
        r["corroboration"] = 1
        r["sources"] = r["source_url"]
        seen[k] = r
        deduped.append(r)
    dup = len(out) - len(deduped)
    out = deduped
    multi = sum(1 for r in out if int(r.get("corroboration") or 1) > 1)

    # 补救 1：来源是 PubMed 检索页时，用论文标题再搜一次拿 canonical 文章页
    n_title = 0
    if not args.no_title_research:
        todo = [r for r in out if r.get("url_resolved") == "unresolved"]
        todo += [r for r in rej_all if r.get("url_resolved") == "unresolved"]
        for r in todo:
            stem = (r.get("source_url") or "").split("#")[0]
            # 优先级：知道 DOI 就直接换 PMID（确定）→ 有真标题就按标题搜 → 否则拿原文短语搜
            url, status = resolve_via_doi(row_cite.get(stem, ""))
            if not url and is_title_usable(row_title.get(stem, "")):
                url, status = (research_title(row_title[stem], api_key) if api_key
                               else ("", "no_api_key"))
            if not url and api_key:
                url, status = research_phrase(r.get("quote", ""), r.get("species", ""), api_key)
            r["title_lookup"] = status
            if url:
                r["source_url"] = url
                r["url_resolved"] = "resolved"
                n_title += 1
        if todo:
            print(f"[title] re-resolved {n_title}/{len(todo)} unresolved sources", flush=True)

    # 分流 2：能自动用 vs 需人工（partial 保留在队列里，不丢）
    for r in out:
        reasons = []
        if r.get("value_in_quote") == "partial":
            reasons.append("value_partial")
        if r.get("species_in_quote") == "none":
            reasons.append("species_not_stated")
        if (r.get("url_resolved") or "") not in ("", "ok", "already", "single",
                                                 "matched", "resolved"):
            reasons.append("url_unresolved")
        if r.get("attribution") == "helper_virus":
            reasons.append("helper_virus")
        if r.get("detection_strength") == "weak":
            reasons.append("weak_detection")
        if r.get("struct_check") == "missing_taxon":
            reasons.append("no_structured_taxon")
        if r.get("struct_check") == "missing_vector":
            reasons.append("no_structured_vector")
        if r.get("attribution") == "status_conflict":
            reasons.append("host_status_conflict")
        # 结构化缺口是"下游能不能直接落库"的标记，独立成列，供 facts 门禁与复核统计
        r["struct_gap"] = ("yes" if r.get("struct_check") in
                           ("missing_taxon", "missing_vector") else "no")
        r["review_reasons"] = ";".join(reasons)
        r["review_status"] = "need_review" if reasons else "auto_ok"

    cols = ["species", "dimension", "fact_type", "value", "taxon", "host_status",
            "vector_taxon", "transmission_mode", "method", "target_gene", "param",
            "strategy", "evidence_type", "quote", "source_url", "source_title",
            "authority", "rerank", "confidence", "species_in_quote", "value_in_quote",
            "value_cover", "dim_check", "detection_strength", "struct_check",
            "struct_gap", "requires_helper", "attribution", "url_resolved",
            "corroboration", "sources", "review_status", "review_reasons",
            "species_stated", "model", "extracted_at"]
    for r in out + rej_all:
        r["fact_type"] = fact_type_of(r)
    with open(OUT, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        w.writerows(out)
    with open(REJ, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols + ["reject_reason"],
                           delimiter="\t", extrasaction="ignore")
        w.writeheader()
        w.writerows(rej_all)
    flagged = sum(1 for r in out if r["species_in_quote"] == "none")
    partial = sum(1 for r in out if r["value_in_quote"] == "partial")
    print(f"[write] {OUT} ({len(out)} assertions, {flagged} without species in quote, "
          f"{partial} partial value support, {dup} duplicates merged)")
    print(f"[write] {REJ} ({len(rej_all)} rejected)")

    # 人工队列：所有 need_review + 仍然没有 canonical URL 的
    need = [r for r in out if r["review_status"] == "need_review"]
    with open(QUEUE, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        w.writerows(need)
    urlq = [r for r in out + rej_all
            if (r.get("url_resolved") or "").startswith("unresolved")]
    with open(URL_QUEUE, "w", encoding="utf-8", newline="") as fh:
        cols_u = ["species", "dimension", "value", "source_url", "title_lookup"]
        w = csv.DictWriter(fh, fieldnames=cols_u + ["canonical_url"],
                           delimiter="\t", extrasaction="ignore")
        w.writeheader()
        for r in urlq:
            w.writerow({**{k: r.get(k, "") for k in cols_u}, "canonical_url": ""})
    print(f"[write] {QUEUE} ({len(need)} need_review)")
    print(f"[write] {URL_QUEUE} ({len(urlq)} still unresolved, canonical_url left blank)")

    # 结构化事实表：默认只保留能直接落库的；--allow-unstructured-facts 时把
    # 缺 taxon/vector_taxon 的断言也放进来（review_status=need_review 已标记，
    # review_reasons 里带 no_structured_taxon/no_structured_vector）。
    FACTS = OUT.parent / "facts_structured.tsv"
    facts, relaxed = select_facts(out, allow_unstructured=args.allow_unstructured_facts)
    with open(FACTS, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        w.writerows(facts)
    by_type: dict[str, int] = {}
    for r in facts:
        by_type[r["fact_type"]] = by_type.get(r["fact_type"], 0) + 1
    print(f"[write] {FACTS} ({len(facts)} structured facts {by_type}"
          + (f", {relaxed} relaxed by --allow-unstructured-facts" if relaxed else "")
          + ")")

    auto = sum(1 for r in out if r["review_status"] == "auto_ok")
    print(f"[stats] auto_ok={auto} need_review={len(out) - auto} "
          f"corroborated={sum(1 for r in out if int(r.get('corroboration') or 1) > 1)} "
          f"detection_targeted={sum(1 for r in out if r.get('detection_strength') == 'targeted')}")


if __name__ == "__main__":
    main()

