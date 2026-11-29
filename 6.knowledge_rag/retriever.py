#!/usr/bin/env python3
"""Plant Virus Knowledge Base Retriever — v5 BM25 passage-level retrieval.

Upgrades over the previous keyword-overlap matcher:
  * Documents are split into passages (~1100 chars) so the LLM context
    contains focused excerpts instead of whole-page dumps.
  * BM25 ranking (IDF-weighted, length-normalised) over full doc text,
    not just the first 3000 characters.
  * Acronym awareness: DPV "Species ... | Acronym: XXV" lines build an
    acronym -> species index, so queries like "CaMV" / "TYLCV" retrieve
    the right document directly.
  * Chinese query support: a built-in zh->en plant-virology term map
    expands the query before BM25 (the corpus itself is English).
  * Same-title passages are capped per document to keep context diverse.
"""

import os
import re
import json
import math
import threading
from pathlib import Path
from typing import Optional
from collections import Counter, defaultdict


# ── 共享病毒名索引（ICTV / NCBI / 缩写 / 模糊）──
def _load_virus_names():
    try:
        import importlib.util as _ilu
        for _cand in (Path(__file__).resolve().parent.parent / "virus_names.py",
                      Path("/opt/plant_virus_db/plant_virus_db_pipeline/virus_names.py")):
            if _cand.exists():
                _spec = _ilu.spec_from_file_location("pv_virus_names", _cand)
                _mod = _ilu.module_from_spec(_spec)
                _spec.loader.exec_module(_mod)
                return _mod
    except Exception as _e:  # pragma: no cover
        print("virus name index unavailable:", _e)
    return None


_VIRUS_NAMES = _load_virus_names()


# ---- document truncation limit ---------------------------------------------
# 单文档正文进入索引/LLM 上下文的上限（字符）。旧版硬编码 text[:12000] 会把
# ICTV/DPV 长报告系统性截断（审计实测 ICTV 正文丢失约 83%，症状/传播/检测
# 等靠后的段落整段检索不到）。默认提高到 60000；需要收紧内存占用时用
# 环境变量 KB_DOC_MAX_CHARS 覆盖。
try:
    KB_DOC_MAX_CHARS = int(os.environ.get("KB_DOC_MAX_CHARS", "60000"))
except ValueError:
    KB_DOC_MAX_CHARS = 60000

# ---- tokenisation ----------------------------------------------------------

STOPWORDS = set("""
a an and are as at be been being but by can could did do does doing for from
had has have having he her here hers him his how i if in into is it its itself
just me more most my no nor not of on or our ours out over own she should so
some such than that the their theirs them then there these they this those
through to too under until up very was we were what when where which while
who whom why will with would you your yours about after again against all
also any because before below between both during each few further having
itself once only other same s t don now get got give given
""".split())

TOKEN_RE = re.compile(r"[a-z0-9]{2,}")

# zh -> en term map for query expansion (corpus is English)
ZH_TERM_MAP = {
    "烟草花叶病毒": "tobacco mosaic virus", "番茄黄化曲叶病毒": "tomato yellow leaf curl virus",
    "黄瓜花叶病毒": "cucumber mosaic virus", "花椰菜花叶病毒": "cauliflower mosaic virus",
    "马铃薯": "potato", "番茄": "tomato", "烟草": "tobacco", "水稻": "rice",
    "柑橘": "citrus", "苹果": "apple", "葡萄": "grape", "玉米": "maize",
    "小麦": "wheat", "大麦": "barley", "黄瓜": "cucumber", "南瓜": "squash",
    "大豆": "soybean", "辣椒": "pepper", "十字花科": "crucifer",
    "传播方式": "transmission", "传播途径": "transmission", "传播": "transmission",
    "介体": "vector", "媒介": "vector", "昆虫介体": "insect vector",
    "蚜虫": "aphid", "飞虱": "planthopper", "叶蝉": "leafhopper", "粉虱": "whitefly",
    "蓟马": "thrips", "线虫": "nematode", "真菌": "fungus", "螨": "mite",
    "种子传播": "seed transmission", "机械传播": "mechanical transmission",
    "嫁接": "grafting", "寄主范围": "host range", "宿主范围": "host range",
    "寄主": "host", "宿主": "host", "症状": "symptom", "病害": "disease",
    "基因组": "genome", "基因组结构": "genome organization", "复制": "replication",
    "衣壳": "capsid", "外壳蛋白": "coat protein", "编码": "encode",
    "蛋白": "protein", "多聚蛋白": "polyprotein", "亚基因组": "subgenomic",
    "卫星": "satellite", "类病毒": "viroid", "病毒": "virus",
    "正链": "positive-sense", "负链": "negative-sense", "单链": "single-stranded",
    "双链": "double-stranded", "环状": "circular", "线状": "filamentous",
    "杆状": "rod-shaped", "球形": "isometric", "分类": "taxonomy",
    "分类地位": "taxonomy", "属": "genus", "科": "family", "种": "species",
    "血清学": "serology", "检测": "detection", "诊断": "diagnosis",
    "防治": "control", "抗性": "resistance", "流行": "epidemiology",
    "地理分布": "geographical distribution", "序列": "sequence",
    "重组": "recombination", "变异": "variability", "株系": "strain",
    "分离物": "isolate", "汁液": "sap", "稳定": "stability",
    "纯化": "purification", "致死温度": "thermal inactivation point",
}


def _tokens(text):
    return [w for w in TOKEN_RE.findall(text.lower()) if w not in STOPWORDS]


def _zh_segments(text):
    return re.findall(r"[\u4e00-\u9fff]+", text)


def _expand_zh(query):
    """把查询里的中文词映射为英文术语（供 BM25 使用）。"""
    extra = []
    for zh, en in ZH_TERM_MAP.items():
        if zh in query:
            extra.append(en)
    return extra


# ---- routing helpers (meta / evidence strength) ----------------------------
# The live endpoint used to send *every* question through BM25 + an LLM call,
# including "数据库一共收录多少病毒".  A generation model cannot count the
# corpus and will happily invent a number.  These helpers let the API answer
# corpus-stat and identity questions from live stats with zero LLM calls — the
# "direct" route of the Agentic-RAG supervisor.

_META_STATS_PATTERNS = tuple(re.compile(p, re.IGNORECASE) for p in (
    r"(数据库|知识库|语料库|系统|平台).{0,12}(收录|包含|覆盖|共有|多少)",
    r"(收录|一共有|总共|共收录).{0,10}(多少|几)(个|条|篇|种)",
    r"多少(个|条|篇|种).{0,8}(病毒|文献|论文|记录|条目|物种|科|属|数据)",
    r"\bhow many (?:plant )?(?:viruses|virus species|species|virus records?|records?|papers?|documents?|entries)\b",
    r"\b(?:size|coverage|statistics|stats)\b.{0,20}\b(?:database|corpus|knowledge base)\b",
    r"\b(?:database|corpus|knowledge base)\b.{0,20}\b(?:size|coverage|statistics|stats|contain|include)\b",
))

_META_IDENTITY_PATTERNS = tuple(re.compile(p, re.IGNORECASE) for p in (
    r"你是谁",
    r"你是什么",
    r"你是(?:什么|哪个|哪一个)(?:模型|AI|大模型|系统|助手|数据库)",
    r"你(?:的)?(?:模型)?(?:底座|基座|backbone)",
    r"谁(?:开发|训练|做)(?:了)?你",
    r"\bwho are you\b",
    r"\bwhat (?:model|llm|ai) (?:are you|is this|powers?)\b",
    r"\bwhich (?:model|llm) (?:are you|do you use)\b",
))


def has_cjk(text):
    return any("\u4e00" <= c <= "\u9fff" for c in text)


def classify_meta_query(query):
    """Return "identity" / "stats" / None for the live (non-LLM) route.

    Deliberately narrower than ``task_classifier``: a false META here would
    suppress a legitimate content answer, so "多少" alone is not enough — the
    pattern must mention the corpus/system or one of its countable nouns.
    """
    if not query:
        return None
    for p in _META_IDENTITY_PATTERNS:
        if p.search(query):
            return "identity"
    for p in _META_STATS_PATTERNS:
        if p.search(query):
            return "stats"
    return None


def identity_answer(lang="en"):
    if lang == "zh":
        return ("我是植物病毒知识库的检索问答助手：检索 ICTV 分类报告、DPV 病毒描述、"
                "ViroidDB 类病毒记录、文献摘要与抗病毒化合物数据，并基于命中的片段生成带 [N] "
                "引用的回答。我不使用检索片段之外的知识作答。")
    return ("I am the plant virus knowledge-base assistant. I retrieve from ICTV "
            "taxonomy reports, DPV virus descriptions, ViroidDB records, paper "
            "abstracts and antiviral-compound profiles, then answer from the "
            "retrieved passages with [N] citations — not from outside knowledge.")


def format_kb_stats(stats, lang="en"):
    """Render the cached corpus statistics as a short, honest answer."""
    sources = stats.get("sources", {})
    total = stats.get("total_docs", 0)
    passages = stats.get("passages", 0)
    if lang == "zh":
        lines = [f"知识库当前收录 {total} 条文档，切分为 {passages} 个检索段落："]
        labels = {"ICTV": "ICTV 分类报告", "DPV": "DPV 病毒描述",
                  "ViroidDB": "ViroidDB 类病毒记录", "Papers": "文献摘要",
                  "Antivirals": "抗病毒化合物", "CountryRegs": "国家检疫法规文件"}
        for src, n in sorted(sources.items(), key=lambda kv: -kv[1]):
            lines.append(f"- {labels.get(src, src)}：{n} 条")
        lines.append("以上数字来自服务端实时统计，不是生成模型的估计值。")
    else:
        lines = [f"The knowledge base currently holds {total} documents split into "
                 f"{passages} retrieval passages:"]
        labels = {"ICTV": "ICTV taxonomy reports", "DPV": "DPV virus descriptions",
                  "ViroidDB": "ViroidDB viroid records", "Papers": "paper abstracts",
                  "Antivirals": "antiviral compounds", "CountryRegs": "national quarantine regulations"}
        for src, n in sorted(sources.items(), key=lambda kv: -kv[1]):
            lines.append(f"- {labels.get(src, src)}: {n}")
        lines.append("These counts are live server-side statistics, not model estimates.")
    return "\n".join(lines)


def evidence_strength(query, results, *, top_n=5, weak_below=0.34):
    """Estimate whether retrieved passages actually cover the question.

    ``coverage`` is the fraction of query content terms that appear anywhere in
    the top fragments.  It is a cheap pre-generation signal: "economic losses
    of PVY in Brazil" against PVY biology fragments scores ~0.2 because only
    the virus name matches.  ``weak`` is then injected into the generator
    prompt as an explicit instruction to refuse rather than pad.

    Returns ``coverage=None`` when the query has no scoreable tokens (e.g. a
    pure-CJK query with no zh→en mapping) — unknown is not "weak".
    """
    terms = set(_tokens(query))
    for en in _expand_zh(query):
        terms.update(_tokens(en))
    if not terms:
        return {"coverage": None, "weak": False, "matched_terms": [], "missing_terms": []}

    blob = " ".join(str(r.get("text") or "") for r in results[:top_n]).lower()
    matched = sorted(t for t in terms if t in blob)
    missing = sorted(t for t in terms if t not in blob)
    coverage = len(matched) / len(terms)
    return {
        "coverage": round(coverage, 3),
        "weak": coverage < weak_below,
        "matched_terms": matched,
        "missing_terms": missing[:12],
    }


def _split_passages(text, max_len=1100):
    """按空行切段并合并到约 max_len；超长单段硬切。

    Backward-compatible wrapper — returns plain strings.  Retrieval uses
    ``_split_passages_with_sections`` so each passage keeps the markdown
    heading it belongs to.
    """
    return [p["text"] for p in _split_passages_with_sections(text, max_len=max_len)]


# Markdown headings in the shipped ICTV/DPV reports: "## Host Range",
# "### Transmission by Vectors", "##### Family: ...".
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


def _split_passages_with_sections(text, max_len=1100):
    """Split into ~max_len passages, each tagged with its heading.

    Why: the LLM used to receive eight isolated 1100-char passages with no
    indication of where they sit in the report.  A paragraph beginning
    "Transmitted by the whitefly, Bemisia tabaci" can come from *Host Range*
    or from *Ecology and Control* — same words, different meaning.  Carrying
    the section title into the fragment header is the cheap version of the
    parent-context completion the Agentic-RAG reference does with parent
    chunks: no re-indexing, no schema change, just provenance.

    A heading always starts a new passage.  Merging across a heading would
    produce a passage labelled with the *first* section while containing
    several later ones — exactly the ambiguity this is meant to remove.
    """
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    passages = []
    cur = ""
    cur_section = ""

    def _flush():
        nonlocal cur
        if cur:
            passages.append({"text": cur, "section": cur_section})
            cur = ""

    for p in paras:
        first_line = p.split("\n", 1)[0].strip()
        m = _HEADING_RE.match(first_line)
        if m:
            _flush()
            cur_section = m.group(2).strip()

        if not cur:
            cur = p
        elif len(cur) + len(p) + 2 <= max_len:
            cur = cur + "\n\n" + p
        else:
            _flush()
            cur = p
        while len(cur) > max_len * 2:
            passages.append({"text": cur[:max_len], "section": cur_section})
            cur = cur[max_len:]
    _flush()
    if passages:
        return passages
    return [{"text": text[:max_len], "section": ""}] if text else []


# ---- knowledge base --------------------------------------------------------

class PlantVirusKnowledgeBase:
    """植物病毒知识库检索器（BM25 段落级）。"""

    def __init__(self, kb_dir: Optional[str] = None):
        self.kb_dir = Path(kb_dir or os.path.dirname(os.path.abspath(__file__)))
        self._docs: list = []      # {source, path, title, summary, text, type}
        self._fields: list = []    # per-doc Family/Genus/Species/Acronym
        self._passages: list = []  # {doc_id, title, source, text}
        self._tf: list = []        # per-passage Counter
        self._dl: list = []        # per-passage token length
        self._idf: dict = {}
        self._avgdl = 1.0
        self._acronym: dict = {}   # ACRONYM(upper) -> doc title(lower)
        self._titles: list = []    # doc titles, lowercase
        self._title_ids: list = []  # per-title canonical virus ids (ICTV/NCBI bridge)
        self._loaded = False
        self._stats_cache: Optional[dict] = None

    # ---- data loading ----

    def load_all(self, base_dir: Optional[str] = None):
        base = Path(base_dir) if base_dir else self.kb_dir
        self._load_ictv(base / "databases" / "ictv_md")
        self._load_dpv(base / "databases" / "dpv_md")
        self._load_viroid(base / "databases" / "viroiddb.json")
        self._load_papers(base)
        self._load_antivirals(base)
        self._load_country_regs(base / "databases" / "country_regs_md")
        self._build_index()
        self._loaded = True
        self._stats_cache = None  # invalidate: counts changed
        print(f"Knowledge base: {len(self._docs)} docs, "
              f"{len(self._passages)} passages, "
              f"{len(self._acronym)} acronyms indexed")

    def stats(self) -> dict:
        """Cached corpus counts for the zero-LLM META route."""
        if self._stats_cache is None:
            counts = Counter(d["source"] for d in self._docs)
            self._stats_cache = {
                "total_docs": len(self._docs),
                "passages": len(self._passages),
                "sources": dict(counts),
                "loaded": self._loaded,
            }
        return self._stats_cache

    def _load_ictv(self, path: Path):
        if not path.exists():
            print(f"  ICTV not found: {path}")
            return
        n0 = len(self._docs)
        for f in sorted(path.glob("*.md")):
            text = f.read_text(encoding="utf-8", errors="replace")
            lines = [l.strip() for l in text.split("\n") if l.strip() and not l.strip().startswith("#")]
            self._docs.append({
                "source": "ICTV", "path": str(f), "title": f.stem,
                "summary": lines[0][:200] if lines else "",
                # 截断会系统性丢失 ICTV 长文内容（靠后的症状/传播/检测段落）；
                # 上限由 KB_DOC_MAX_CHARS 控制（默认 60000），不要改回小常数。
                "text": text[:KB_DOC_MAX_CHARS], "type": "taxonomy",
            })
        print(f"  ICTV: {len(self._docs) - n0} docs")

    def _load_dpv(self, path: Path):
        if not path.exists():
            print(f"  DPV not found: {path}")
            return
        n0 = len(self._docs)
        for f in sorted(path.glob("*.md")):
            text = f.read_text(encoding="utf-8", errors="replace")
            self._docs.append({
                "source": "DPV", "path": str(f),
                # 新批次文件带 _DPV<编号> 后缀（同一物种的原始/修订记录）。
                # 标题去掉编号，否则同一物种会以 “Alfalfa mosaic virus DPV46”
                # 的形式进入引用/实体识别，和旧记录对不上。
                "title": re.sub(r"_DPV\d+$", "", f.stem).replace("_", " "),
                # 同 ICTV：截断会系统性丢失 DPV 长描述的后半部分；
                # 上限由 KB_DOC_MAX_CHARS 控制（默认 60000）。
                "summary": "", "text": text[:KB_DOC_MAX_CHARS], "type": "plant_virus",
            })
        print(f"  DPV: {len(self._docs) - n0} docs")

    def _load_country_regs(self, path: Path):
        """加载镜像的国家检疫法规文件（每份文件一个 md，带国家/来源元数据）。"""
        if not path.exists():
            print(f"  CountryRegs not found: {path}")
            return
        n0 = len(self._docs)
        for f in sorted(path.glob("*.md")):
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            if not text.strip():
                continue
            lines = [l.strip() for l in text.split(chr(10)) if l.strip() and not l.strip().startswith("#")]
            self._docs.append({
                "source": "CountryRegs", "path": str(f), "title": f.stem.replace("_", " "),
                "summary": lines[0][:200] if lines else "",
                "text": text[:KB_DOC_MAX_CHARS], "type": "country_regulation",
            })
        print(f"  CountryRegs: {len(self._docs) - n0} docs")

    def _load_viroid(self, path: Path):
        if not path.exists():
            print(f"  ViroidDB not found: {path}")
            return
        n0 = len(self._docs)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            items = data.values() if isinstance(data, dict) else data
            for item in items:
                if not isinstance(item, dict):
                    continue
                name = item.get("species") or item.get("name") or item.get("accession", "viroid")
                self._docs.append({
                    "source": "ViroidDB", "path": "", "title": str(name),
                    "summary": "", "text": self._viroid_text(item)[:6000],
                    "type": "viroid",
                })
            print(f"  ViroidDB: {len(self._docs) - n0} docs")
        except Exception as e:
            print(f"  ViroidDB error: {e}")

    def _load_papers(self, base: Path):
        """加载文献追踪模块的论文摘要（Papers 源，带 DOI/PMID/物种标注）。

        三个来源，按 PMID/标题去重（先加载的优先）：
          data_17cats/ — 2019-2026 近期文献全集备份（8.8k 篇，97% 带病毒/宿主标注）
          web/data/    — 现行文献库年份文件（1941-2026，每周更新）
          papers.json  — 文献管线全量合并库（2026-09-28 重构后文献主体在此，
                         年份文件只留现行精选集；此来源补齐长尾，条目自带 year）
        """
        lit_root = base.parent / "7.literature_tracker" / "web"
        seen_pmid = set()
        seen_key = set()
        n0 = len(self._docs)
        for dpath in (lit_root / "data_17cats", lit_root / "data"):
            if not dpath.exists():
                print(f"  Papers not found: {dpath}")
                continue
            added = 0
            for f in sorted(dpath.glob("*.json")):
                if not re.fullmatch(r"[12][09]\d\d", f.stem):
                    continue  # 只取年份文件（data.json/index.json/monthly 等不读）
                try:
                    d = json.loads(f.read_text(encoding="utf-8"))
                except Exception:
                    continue
                papers = d if isinstance(d, list) else d.get("papers", [])
                added += self._add_papers(papers, f.stem, str(f), seen_pmid, seen_key)
            print(f"  Papers[{dpath.name}]: +{added} docs (cum {len(self._docs)-n0})")
        for ppath in (lit_root.parent / "papers.json",
                      lit_root.parent / "data" / "papers.json"):
            if ppath.exists():
                try:
                    d = json.loads(ppath.read_text(encoding="utf-8"))
                except Exception as e:
                    print(f"  Papers[{ppath.name}] error: {e}")
                    break
                papers = d if isinstance(d, list) else d.get("papers", [])
                added = self._add_papers(papers, "", str(ppath), seen_pmid, seen_key)
                print(f"  Papers[{ppath.name}]: +{added} docs (cum {len(self._docs)-n0})")
                break

    def _add_papers(self, papers, default_year, src_path, seen_pmid, seen_key) -> int:
        """把论文列表并入 _docs（按 PMID/标题去重，先加载的来源优先），返回新增篇数。"""
        added = 0
        for p in papers:
            if not isinstance(p, dict):
                continue
            pmid = str(p.get("pmid") or "").strip()
            title = (p.get("title") or "").strip()
            abstract = (p.get("abstract") or "").strip()
            if not title and not abstract:
                continue
            key = pmid or f"t:{title.lower()[:80]}"
            if key in seen_pmid or key in seen_key:
                continue
            seen_key.add(key)
            if pmid:
                seen_pmid.add(pmid)
            meta = []
            for k, label in (("journal", "Journal"), ("virus_name", "Virus"),
                             ("host_plant", "Host"), ("first_author", "First author")):
                v = (p.get(k) or "").strip()
                if v:
                    meta.append(f"{label}: {v}")
            sp = (p.get("associated_species") or "").strip()
            if sp and not (p.get("virus_name") or "").strip():
                meta.append(f"Virus: {sp[:200]}")
            text = "\n".join(meta + ["", (abstract or title)[:5000]])
            self._docs.append({
                "source": "Papers", "path": src_path,
                "title": (title[:140] or f"Paper PMID {p.get('pmid', '?')}"),
                "summary": "", "text": text[:6000], "type": "paper",
                "doi": (p.get("doi") or "").strip(),
                "pmid": pmid,
                "year": str(p.get("year") or default_year),
            })
            added += 1
        return added

    def _load_antivirals(self, base: Path):
        """加载抗病毒物质聚合文档（kg inhibited_by 三元组聚合，见 build_antivirals.py）。"""
        path = base.parent / "docs" / "data" / "antivirals.json"
        if not path.exists():
            print(f"  Antivirals not found: {path}")
            return
        n0 = len(self._docs)
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"  Antivirals error: {e}")
            return
        for comp in d.get("compounds", []):
            if comp.get("n_viruses", 0) < 1:
                continue
            lines = [f"Antiviral compound: {comp['name']}",
                     f"Inhibits {comp['n_viruses']} plant virus species "
                     f"(from {comp['n_papers']} research papers):"]
            for v in comp.get("viruses", [])[:25]:
                src = f" doi:{v['doi']}" if v.get("doi") else (f" PMID:{v['pmid']}" if v.get("pmid") else "")
                yr = f" ({v['years'][0]})" if v.get("years") else ""
                ev = f" — \"{v['evidence']}\"" if v.get("evidence") else ""
                lines.append(f"- {v['virus']}{yr}{src}{ev}")
            self._docs.append({
                "source": "Antivirals", "path": str(path),
                "title": f"{comp['name']} (antiviral compound)",
                "summary": "", "text": "\n".join(lines)[:6000], "type": "antiviral",
            })
        print(f"  Antivirals: {len(self._docs) - n0} docs")

    @staticmethod
    def _viroid_text(item):
        """把 ViroidDB JSON 条目转成 LLM 友好的可读文本。"""
        order = ["species", "genus", "family", "host", "isolate", "country",
                 "geoLocation", "length", "moleculeType", "sequenceType",
                 "nucCompleteness", "accession", "identicalSeqs", "releaseDate",
                 "submitters", "publications"]
        lines = []
        for k in order:
            v = item.get(k)
            if v not in (None, "", []):
                lines.append(f"{k.replace('_', ' ').capitalize()}: {v}")
        for k, v in item.items():  # 其余字段（跳过序列本身）
            if k in order or k.lower() in ("sequence", "seq"):
                continue
            if v not in (None, "", []):
                lines.append(f"{k.replace('_', ' ').capitalize()}: {v}")
        seq = item.get("sequence") or item.get("seq")
        if seq:
            lines.append(f"Sequence length: {len(seq)} nt")
        return "\n".join(lines)

    # ---- index building ----

    def _build_index(self):
        # per-doc fields + acronym map
        for doc in self._docs:
            fields = {}
            m = re.search(r"#####\s*Species:\s*([^\n|]+?)(?:\s*\|\s*Acronym:\s*([A-Za-z0-9 ,-]+))?\s*$",
                          doc["text"], re.MULTILINE)
            if m:
                fields["Species"] = m.group(1).strip()
                if m.group(2):
                    fields["Acronym"] = m.group(2).strip()
            for pat, name in [(r"#####\s*Family:\s*([^\n]+)", "Family"),
                              (r"#####\s*Genus:\s*([^\n]+)", "Genus")]:
                mm = re.search(pat, doc["text"])
                if mm:
                    fields[name] = mm.group(1).strip()
            mm = re.search(r"Acronym:\s*([A-Z][A-Za-z0-9-]{1,10})", doc["text"])
            if mm and "Acronym" not in fields:
                fields["Acronym"] = mm.group(1)
            self._fields.append(fields)

        self._titles = [doc["title"].lower() for doc in self._docs]
        if _VIRUS_NAMES is not None and _VIRUS_NAMES.names.ready:
            self._title_ids = [set(_VIRUS_NAMES.names.ids(doc["title"])) for doc in self._docs]
        else:
            self._title_ids = [set() for _ in self._docs]

        # passages
        for doc_id, doc in enumerate(self._docs):
            for p in _split_passages_with_sections(doc["text"]):
                # DPV references/figure-caption/TOC sections are term-rich but
                # content-free; they otherwise hijack the top retrieval slots.
                if doc["source"] == "DPV" and (
                        p["section"].startswith("References list")
                        or p["section"].strip() in ("Figures", "Contents")):
                    continue
                self._passages.append({
                    "doc_id": doc_id, "title": doc["title"],
                    "source": doc["source"], "text": p["text"],
                    "section": p["section"],
                })

        # BM25 statistics
        self._tf = [Counter(_tokens(p["text"])) for p in self._passages]
        self._dl = [sum(tf.values()) or 1 for tf in self._tf]
        # per-doc passage order: lets hybrid.expand_struct() pull the sections
        # neighbouring a hit (DPV/ICTV entries have ~30-70 sections each, so a
        # 2-passage cap otherwise hides the section that carries the answer).
        self._doc_passage_idx = {}
        for pid, p in enumerate(self._passages):
            self._doc_passage_idx.setdefault(p["doc_id"], []).append(pid)
        # hot-loop helpers: avoid per-passage dict lookups in search()
        self._doc_of_passage = [p["doc_id"] for p in self._passages]
        self._dl_avg = (sum(self._dl) / len(self._dl)) if self._dl else 1.0
        df = Counter()
        for tf in self._tf:
            df.update(tf.keys())
        n = len(self._passages)
        self._idf = {t: math.log(1.0 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}
        self._avgdl = (sum(self._dl) / n) if n else 1.0
        # OOV morphology bridge: "Nicaraguan" -> "Nicaragua", "Jordanian" ->
        # "Jordan". Without it the BM25 leg (and the BM25 fallback used when the
        # box is loaded) scores 0 for demonyms/plurals that differ from the
        # corpus form, so a country's own documents never surface.
        self._prefix6 = {}
        for t in self._idf:
            if len(t) >= 6:
                p = t[:6]
                cur = self._prefix6.get(p)
                if cur is None or len(t) < len(cur):
                    self._prefix6[p] = t

        # acronym -> species title
        for doc_id, fields in enumerate(self._fields):
            acr = fields.get("Acronym", "")
            if acr:
                for a in re.split(r"[ ,;/]+", acr):
                    if 2 <= len(a) <= 10:
                        self._acronym.setdefault(a.upper(), self._titles[doc_id])
            # DPV 标题本身通常就是物种名
            sp = fields.get("Species", "")
            if sp:
                for a in re.findall(r"\b([A-Z]{2,6})\b", sp):
                    self._acronym.setdefault(a, self._titles[doc_id])

    # ---- retrieval ----

    def search(self, query: str, top_k: int = 8, per_doc_limit: int = 2) -> list:
        """BM25 段落检索，返回 top_k 个段落（同一文档最多 per_doc_limit 段）。"""
        if not self._loaded or not self._passages:
            return []

        q_tokens = set(_tokens(query))
        for en in _expand_zh(query):
            q_tokens.update(_tokens(en))

        # ICTV / NCBI 互查：文档里可能只用另一种命名，两边都进检索词；
        # 别名未命中时再补拼写近似的物种名，实现模糊检索。
        alias_ids = set()
        if _VIRUS_NAMES is not None and _VIRUS_NAMES.names.ready:
            idx = _VIRUS_NAMES.names
            alias_ids = set(idx.resolve(query)[0])
            for name in idx.expand(query, limit=8):
                q_tokens.update(_tokens(name))
            if not alias_ids:
                for name in idx.close_terms(query, limit=4):
                    q_tokens.update(_tokens(name))

        # acronym expansion: 查询里的缩写（TMV / CaMV / TYLCV…）
        boosted_titles = set()
        for w in re.findall(r"[A-Za-z][A-Za-z0-9-]+", query):
            t = self._acronym.get(w.upper())
            if t and (w.isupper() or any(c.isupper() for c in w)):
                boosted_titles.add(t)
                q_tokens.update(_tokens(t))

        # title substring boost: 查询直接包含物种名
        ql = query.lower()
        title_hit = set()
        for i, title in enumerate(self._titles):
            if len(title) > 8 and title in ql:
                title_hit.add(i)
        # 标题与该查询指向同一物种（任一命名）→ 同等实体加成
        if alias_ids:
            for i, tids in enumerate(self._title_ids):
                if tids and tids.intersection(alias_ids):
                    title_hit.add(i)

        k1, b = 1.5, 0.75
        idf_get = self._idf.get
        tf_list = self._tf
        dl_list = self._dl
        doc_of = self._doc_of_passage
        titles = self._titles
        nt = len(q_tokens) or 1
        inv_avgdl = 1.0 / (self._avgdl or 1.0)
        # bridge OOV morphology for the lexical leg (coverage keeps the original
        # term count, only scoring sees the expanded set)
        for t in tuple(q_tokens):
            if idf_get(t) is None and len(t) >= 6:
                cand = self._prefix6.get(t[:6])
                if cand:
                    q_tokens.add(cand)
        scores = defaultdict(float)
        coverage: dict[int, float] = {}
        for pid, tf in enumerate(tf_list):
            s = 0.0
            hits = 0
            for term in q_tokens:
                f = tf.get(term)
                if f:
                    hits += 1
                    s += idf_get(term, 0.0) * f * (k1 + 1) / (f + k1 * (1 - b + b * dl_list[pid] * inv_avgdl))
            # 实体命中加成：精确物种名 >> 缩写展开 >> 普通 BM25
            doc_id = doc_of[pid]
            if doc_id in title_hit:
                s += 25.0
            if titles[doc_id] in boosted_titles:
                s += 10.0
            if s > 0:
                scores[pid] = s
                # Query-term coverage: the evidence gate uses this to tell
                # "answered the question" from "matched one keyword".
                coverage[pid] = hits / nt

        ranked = sorted(scores.items(), key=lambda x: -x[1])

        results, doc_count = [], Counter()
        for pid, score in ranked:
            p = self._passages[pid]
            if doc_count[p["doc_id"]] >= per_doc_limit:
                continue
            doc_count[p["doc_id"]] += 1
            doc = self._docs[p["doc_id"]]
            item = {
                "title": p["title"],
                "source": p["source"],
                "section": p.get("section", ""),
                "text": p["text"][:1800],
                "fields": self._fields[p["doc_id"]],
                "score": round(score, 2),
                "coverage": round(coverage.get(pid, 0.0), 3),
                "doc_id": p["doc_id"],
                "pid": pid,
            }
            for extra in ("doi", "pmid", "year"):
                if doc.get(extra):
                    item[extra] = doc[extra]
            results.append(item)
            if len(results) >= top_k:
                break
        return results

    def search_full_text(self, query: str, top_k: int = 3) -> list:
        """全文模糊搜索兜底。"""
        results = []
        ql = query.lower()
        if not ql:
            return results
        for doc in self._docs:
            text_lower = doc["text"].lower()
            count = text_lower.count(ql)
            if count > 0:
                results.append({
                    "title": doc["title"], "source": doc["source"],
                    "text": doc["text"][:3000], "matches": count,
                })
        results.sort(key=lambda x: (-x["matches"], x["title"]))
        return results[:top_k]


# ---- module-level singleton ----

_kb: Optional[PlantVirusKnowledgeBase] = None


_get_kb_lock = threading.Lock()


def get_kb(base_dir: Optional[str] = None) -> PlantVirusKnowledgeBase:
    """Process-wide singleton. Locked: api_server, hybrid and the research
    routes can all ask for it at boot; without the lock two 132k-passage
    indexes are built (double RAM, double load time)."""
    global _kb
    if _kb is not None:
        return _kb
    with _get_kb_lock:
        if _kb is None:
            kb = PlantVirusKnowledgeBase()
            kb.load_all(base_dir)
            _kb = kb
        return _kb
