#!/usr/bin/env python3
"""
Step 5: Plant Virus Primer Database Web Interface
========================================================================
基于 Flask 的 Web 应用，提供:

  功能:
    1. 首页 — 数据库概览 + 快速搜索
    2. 搜索页 — 按Species/属/科/类型/Score搜索引物
    3. Species详情页 — 某Species的所有引物 (含验证信息)
    4. 引物详情页 — 单对引物的完整信息 (序列/探针/验证)
    5. 批量下载 — 导出 FASTA/CSV
    6. API — JSON 接口供外部调用

  技术栈:
    - Flask (Web 框架)
    - SQLite (数据存储)
    - Jinja2 (模板引擎, 内嵌 HTML)
    - Bootstrap 5 (CSS, CDN 加载)

启动:
  python step5_web_server.py
  # 浏览器打开 http://localhost:5000

生产部署:
  gunicorn -w 4 -b 0.0.0.0:5000 step5_web_server:app
"""

import argparse
import logging
import os
import re
import sys
import json
import sqlite3
import threading
import time
from pathlib import Path
from datetime import datetime
from typing import Optional
from urllib.parse import quote, urlparse, parse_qs, unquote

# ______________________________________________________________________
DB_PATH = Path("primer_database.db")

# 加载服务器端 AI 配置 (不暴露给前端)
def _load_env(paths=None):
    if paths is None:
        paths = [Path("/opt/plant_virus_db/.env"), Path(".env")]
    cfg = {}
    for p in paths:
        if p.exists():
            with open(p) as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        cfg[k.strip()] = v.strip().strip('"').strip("'")
    return cfg

SERVER_AI_CONFIG = _load_env()

# ── /api/chat 安全常量 (P0-5) ──
# LLM 端点由服务端固定为 DeepSeek 官方地址: 客户端传入的 api_url 一律忽略 (防 SSRF);
# key 由浏览器用户自备, 服务器不再提供/回退任何 key。
DEEPSEEK_CHAT_API_URL = "https://api.deepseek.com/v1/chat/completions"
MAX_CHAT_MSG_BYTES = 32 * 1024  # 单条消息长度上限 32KB

# 加载 ICTV 名称映射表 (内存缓存，避免每次请求读文件)
NAME_MAP = {}
_name_map_candidates = (
    Path("/opt/plant_virus_db/plant_virus_db_pipeline/data/site/name_mapping.tsv"),
    Path(__file__).resolve().parent.parent.parent.parent / "data" / "site" / "name_mapping.tsv",
)
_name_map_path = next((p for p in _name_map_candidates if p.exists()), None)
if _name_map_path:
    import csv as _csv
    with open(_name_map_path, encoding='utf-8') as f:
        for row in _csv.DictReader(f, delimiter='\t'):
            NAME_MAP[row.get('Lookup_Key', '')] = {
                'ICTV_Name': row.get('ICTV_Name', ''),
                'Common_Name': row.get('Common_Name', ''),
                'Abbreviation': row.get('Abbreviation', '')
            }
    print(f"Loaded {len(NAME_MAP)} name mappings into memory")

# ── 病毒中文名典（data/site/virus_names_zh.tsv，由 scripts/build_zh_names.py 维护）──
# 物种行并入 NAME_MAP（Lookup_Key=中文名, ICTV_Name=规范名），中文提问与英文别名
# 走同一条解析链路；属/科行进 GENUS_ZH / FAMILY_ZH，供未命中物种时的属科级兜底。
GENUS_ZH = {}
FAMILY_ZH = {}
_zh_map_candidates = (
    Path("/opt/plant_virus_db/plant_virus_db_pipeline/data/site/virus_names_zh.tsv"),
    Path(__file__).resolve().parent.parent.parent.parent / "data" / "site" / "virus_names_zh.tsv",
)
_zh_map_path = next((p for p in _zh_map_candidates if p.exists()), None)
if _zh_map_path:
    import csv as _csv
    with open(_zh_map_path, encoding='utf-8') as _f:
        for _row in _csv.DictReader(_f, delimiter='\t'):
            _zh = (_row.get('Zh_Name') or '').strip()
            if not _zh:
                continue
            _kind = (_row.get('Kind') or 'species').strip().lower()
            _tgt = (_row.get('Target') or '').strip()
            if _kind == 'species':
                if not _tgt:
                    _src = NAME_MAP.get((_row.get('English_Key') or '').strip().lower())
                    _tgt = _src['ICTV_Name'] if _src else ''
                if _tgt and _zh.lower() not in NAME_MAP:
                    NAME_MAP[_zh.lower()] = {'ICTV_Name': _tgt,
                                             'Common_Name': (_row.get('English_Key') or '').strip(),
                                             'Abbreviation': ''}
            elif _kind == 'genus' and _tgt:
                GENUS_ZH[_zh] = _tgt
            elif _kind == 'family' and _tgt:
                FAMILY_ZH[_zh] = _tgt
    print(f"Loaded zh virus names: {len(GENUS_ZH)} genera, {len(FAMILY_ZH)} families (+species aliases)")


# ── 共享病毒名索引（ICTV / NCBI / 缩写 / 模糊）──
def _load_virus_names():
    try:
        import importlib.util as _ilu
        from pathlib import Path as _P
        for _cand in (_P(__file__).resolve().parent.parent.parent.parent / "virus_names.py",
                      _P("/opt/plant_virus_db/plant_virus_db_pipeline/virus_names.py")):
            if _cand.exists():
                _spec = _ilu.spec_from_file_location("pv_virus_names", _cand)
                _mod = _ilu.module_from_spec(_spec)
                _spec.loader.exec_module(_mod)
                return _mod
    except Exception as _e:  # pragma: no cover - index is optional
        print("virus name index unavailable:", _e)
    return None

_VIRUS_NAMES = _load_virus_names()


def _expand_search_terms(query):
    """将搜索词扩展为 [原始词, ICTV名, NCBI名, 通用名, 缩写]。

    优先走共享别名索引（data/site/virus_aliases.json）：ICTV 与 NCBI
    两种命名互查、缩写还原；索引未命中时再补一批模糊近似名（拼写错误）。
    """
    terms = [query]
    ql = query.lower().strip()
    if ql in NAME_MAP:
        m = NAME_MAP[ql]
        for k in ('ICTV_Name', 'Common_Name', 'Abbreviation'):
            v = m.get(k, '').strip()
            if v and v.lower() != ql and v not in terms:
                terms.append(v)
    if _VIRUS_NAMES is not None and _VIRUS_NAMES.names.ready:
        idx = _VIRUS_NAMES.names
        for t in idx.expand(query, limit=10):
            if t and t.lower() != ql and t not in terms:
                terms.append(t)
        if len(terms) == 1:          # 别名也没命中 → 按拼写接近度兜底
            for t in idx.close_terms(query, limit=6):
                if t.lower() != ql and t not in terms:
                    terms.append(t)
    return terms

# ── /api/chat AI 助手：物种别名词典 + 站点事实表 + 本机 RAG 接口 ──
SPECIES_ALIASES = None   # 延迟构建: {小写别名: ICTV 规范名}
SPECIES_ZH_KEYS = []     # 含汉字的别名 key（最长优先）：中文提问整串扫描用


def _build_species_aliases():
    global SPECIES_ALIASES, SPECIES_ZH_KEYS
    if SPECIES_ALIASES is None:
        aliases = {}
        for lk, row in NAME_MAP.items():
            canon = (row.get('ICTV_Name') or '').strip()
            if not canon:
                continue
            vals = [(row.get('Common_Name') or '').strip(),
                    (row.get('Abbreviation') or '').strip()]
            # 中文名只存在于 Lookup_Key 列（英文行的别名已由上两列覆盖）
            if any('\u4e00' <= ch <= '\u9fff' for ch in (lk or '')):
                vals.append(lk)
            for v in [canon] + vals:
                key = v.lower()
                if len(key) < 3:
                    continue
                lst = aliases.setdefault(key, [])
                if canon not in lst:
                    lst.append(canon)
        SPECIES_ZH_KEYS = sorted((k for k in aliases
                                  if any('\u4e00' <= ch <= '\u9fff' for ch in k)),
                                 key=len, reverse=True)
        SPECIES_ALIASES = aliases
    return SPECIES_ALIASES


def _extract_species_from_message(msg, max_species=5):
    """扫描消息里的物种名（拉丁名/通用名/缩写），n-gram 最长匹配优先。
    返回 [(ICTV规范名, 用户原文)]；一个缩写对应多个物种时全部返回（如 CMV），
    交由后续 DB 记录与 LLM 消歧。与触发词/语序无关，中英文均可。"""
    import re as _re
    aliases = _build_species_aliases()
    if not aliases:
        return []
    tokens = _re.findall(r"[A-Za-z0-9][A-Za-z0-9\-']*", msg)  # 首字符允许数字：Coptis virus 1 等名字以数字结尾
    low = [t.lower() for t in tokens]
    n = len(low)
    found, seen, i = [], set(), 0
    while i < n:
        hit = None
        for w in range(min(6, n - i), 0, -1):
            canons = aliases.get(' '.join(low[i:i + w]))
            if canons:
                hit = (w, canons)
                break
        if hit is None:
            i += 1
            continue
        w, canons = hit
        for canon in canons:
            if canon not in seen:
                seen.add(canon)
                found.append((canon, ' '.join(tokens[i:i + w])))
                if len(found) >= max_species:
                    break
        i += w
    # 中文整串扫描：ASCII 分词切不出中文别名，单独走最长匹配（_scan_zh_names）
    for canon, matched in _scan_zh_names(msg)[0]:
        if canon not in seen:
            seen.add(canon)
            found.append((canon, matched))
    if max_species > 0:
        del found[max_species:]
    return found


def _scan_zh_names(msg):
    """中文整串扫描（最长优先、命中即遮蔽）：一次取齐物种/属/科中文名。
    返回 ([(物种规范名, 命中的中文名)], 属, 科)。遮蔽防止"烟草花叶病毒"
    误命中"烟草花叶病毒属"这类包含关系。"""
    aliases = _build_species_aliases()
    entries = [(k, 'sp', aliases[k]) for k in SPECIES_ZH_KEYS]
    entries += [(k, 'genus', v) for k, v in GENUS_ZH.items()]
    entries += [(k, 'family', v) for k, v in FAMILY_ZH.items()]
    entries.sort(key=lambda e: len(e[0]), reverse=True)
    hits, genus, family = [], None, None
    masked = msg or ''
    for k, kind, payload in entries:
        if k in masked:
            masked = masked.replace(k, ' ')
            if kind == 'sp':
                for c in payload:
                    if c not in [h[0] for h in hits] and len(hits) < 5:
                        hits.append((c, k))
            elif kind == 'genus' and not genus:
                genus = payload
            elif kind == 'family' and not family:
                family = payload
    return hits, genus, family


# 站点事实表（explorer / reference_db 分支用的真实数字，~7KB，随进程常驻）
SITE_FACTS = {}
for _facts_path in (Path("/opt/plant_virus_db/plant_virus_db_pipeline/data/site/dashboard_stats.json"),
                    Path(__file__).resolve().parent.parent.parent.parent / "data" / "site" / "dashboard_stats.json"):
    if _facts_path.exists():
        try:
            SITE_FACTS = json.loads(_facts_path.read_text(encoding='utf-8'))
            break
        except Exception:
            pass

# 本机知识库 RAG 检索接口（explorer / reference_db 分支接地用，纯检索不花 LLM）
KB_SEARCH_URL = SERVER_AI_CONFIG.get('KB_SEARCH_URL', 'http://127.0.0.1:5002/search')
KB_QUERY_URL = SERVER_AI_CONFIG.get('KB_QUERY_URL', 'http://127.0.0.1:5002/query')

# 文献追踪站（:5003）检索接口：给 /api/chat 的"相关文献"卡片取数。
# 只在本机回环调用，1.5s 超时；取不到就跳过该卡片，不影响回答。
LIT_SEARCH_URL = SERVER_AI_CONFIG.get('LIT_SEARCH_URL', 'http://127.0.0.1:5003/literature/api/papers/filtered')

# 文献追踪站（src/knowledge/literature_tracker）实时统计：/api/chat 所有页面 persona 共享的
# 站级事实，读 tracker 预生成的 stats.json（mtime 缓存，文件不变化就不重读）。
_LIT_FACTS = {"mtime": None, "data": None}


def _literature_facts():
    try:
        path = next(p for p in _pipeline_candidates("src/knowledge/literature_tracker/web/data/stats.json") if p.exists())
    except StopIteration:
        return None
    try:
        mtime = path.stat().st_mtime
        if _LIT_FACTS["mtime"] != mtime:
            d = json.loads(path.read_text(encoding='utf-8'))
            years = sorted(int(y) for y in (d.get("by_year") or {}))
            _LIT_FACTS["data"] = {
                "total": d.get("total", 0),
                "year_min": years[0] if years else "?",
                "year_max": years[-1] if years else "?",
                "n_cat": len(d.get("by_category") or {}),
                "ai_pct": round(100.0 * (d.get("ai_summarized") or 0) / d["total"], 1) if d.get("total") else 0,
                "last_updated": d.get("last_updated", ""),
            }
            _LIT_FACTS["mtime"] = mtime
        return _LIT_FACTS["data"]
    except Exception:
        return None


# ── 跨库取数：媒介-宿主库（src/tools/plant_insect）+ 症状照片库（data/site）──
def _pipeline_candidates(rel):
    return (Path("/opt/plant_virus_db/plant_virus_db_pipeline") / rel,
            Path(__file__).resolve().parent.parent.parent.parent / rel)

_VECTOR_INDEX = None
_PHOTO_INDEX = None
_SYMPTOM_INDEX = None


def _bridge_canonical(name):
    """俗名/别名 → ICTV 规范名（走别名词典，取首个命中）。"""
    lst = _build_species_aliases().get((name or '').strip().lower())
    return lst[0] if lst else None


def _canon_of(name):
    """词典直接命中失败时退回 n-gram 扫描（如 'Alfamovirus AMV' → AMV → Alfalfa mosaic virus）。"""
    canon = _bridge_canonical(name)
    if canon:
        return canon
    ext = _extract_species_from_message(name or '', 1)
    return ext[0][0] if ext else None


def _build_vector_index():
    global _VECTOR_INDEX
    if _VECTOR_INDEX is None:
        _VECTOR_INDEX = {}
        for p in _pipeline_candidates("src/tools/plant_insect/virus_vector_merged.json"):
            if not p.exists():
                continue
            try:
                d = json.loads(p.read_text(encoding='utf-8'))
            except Exception:
                continue
            for v in d.get('viruses') or []:
                names = [v.get('ictv_name') or '', v.get('canonical_name') or '']
                names += list(v.get('matched_names') or [])
                for nm in names:
                    canon = _bridge_canonical(nm)
                    if canon:
                        _VECTOR_INDEX.setdefault(canon, v)
            break
    return _VECTOR_INDEX


def _build_media_indexes():
    global _PHOTO_INDEX, _SYMPTOM_INDEX
    if _PHOTO_INDEX is not None:
        return
    _PHOTO_INDEX, _SYMPTOM_INDEX = {}, {}
    for p in _pipeline_candidates("data/site/unified_gallery.json"):
        if p.exists():
            try:
                items = json.loads(p.read_text(encoding='utf-8'))
            except Exception:
                items = []
            for it in items or []:
                canon = _canon_of((it.get('virus_ictv') or '') or (it.get('virus') or ''))
                if not canon:
                    continue
                lst = _PHOTO_INDEX.setdefault(canon, [])
                if len(lst) < 3:
                    lst.append({'thumb': (it.get('thumb') or '').strip(),
                                'full': (it.get('full') or '').strip(),
                                'caption': (it.get('capt') or it.get('caption') or '').strip()[:120]})
            break
    for p in _pipeline_candidates("data/site/symptom_table.json"):
        if p.exists():
            try:
                items = json.loads(p.read_text(encoding='utf-8'))
            except Exception:
                items = []
            for it in items or []:
                canon = _canon_of(it.get('virus') or '')
                s = (it.get('symptoms_std') or it.get('symptoms') or '').strip()
                if not canon or not s:
                    continue
                host = (it.get('host_latin') or '').strip()
                entry = s + ((' (host: ' + host + ')') if host else '')
                lst = _SYMPTOM_INDEX.setdefault(canon, [])
                if entry not in lst and len(lst) < 4:
                    lst.append(entry)
            break


_PROFILE_INDEX = {"mtime": None, "exact": {}, "alias": {}, "by_slug": {}, "path": None}
_PROFILE_CACHE = {}


def _profile_norm(s):
    return re.sub(r'[^a-z0-9]+', '', (s or '').lower())


def _profile_index():
    """data/site/virus_pages/index.json → 名称/ICTV/别名 → 档案实体（mtime 缓存）。"""
    for p in _pipeline_candidates("data/site/virus_pages/index.json"):
        if not p.exists():
            continue
        try:
            mtime = p.stat().st_mtime
            if _PROFILE_INDEX["mtime"] == mtime:
                return _PROFILE_INDEX
            doc = json.loads(p.read_text(encoding='utf-8'))
            exact, alias, by_slug = {}, {}, {}
            for e in doc.get("entities") or []:
                for nm in (e.get("n"), e.get("i")):
                    if nm:
                        exact.setdefault(_profile_norm(nm), e)
                for nm in (e.get("z"), *(e.get("a") or [])):
                    if nm:
                        alias.setdefault(_profile_norm(nm), e)
                if e.get("s"):
                    by_slug[e["s"]] = e
            _PROFILE_INDEX.update({"mtime": mtime, "exact": exact,
                                   "alias": alias, "by_slug": by_slug, "path": p})
            return _PROFILE_INDEX
        except Exception:
            break
    return _PROFILE_INDEX


def _load_profile_json(slug):
    if not slug:
        return None
    key = "profile:" + slug
    for p in _pipeline_candidates(f"data/site/virus_pages/{slug}.json"):
        if not p.exists():
            continue
        try:
            mtime = p.stat().st_mtime
            hit = _PROFILE_CACHE.get(key)
            if hit and hit[0] == mtime:
                return hit[1]
            data = json.loads(p.read_text(encoding='utf-8'))
            if len(_PROFILE_CACHE) > 64:
                _PROFILE_CACHE.clear()
            _PROFILE_CACHE[key] = (mtime, data)
            return data
        except Exception:
            return None
    return None


def _load_ai_summary(slug, zh):
    lang = 'zh' if zh else 'en'
    key = f"summary:{slug}:{lang}"
    for p in _pipeline_candidates(f"data/site/virus_ai_summaries/{slug}.{lang}.json"):
        if not p.exists():
            continue
        try:
            mtime = p.stat().st_mtime
            hit = _PROFILE_CACHE.get(key)
            if hit and hit[0] == mtime:
                return hit[1]
            data = json.loads(p.read_text(encoding='utf-8'))
            if len(_PROFILE_CACHE) > 64:
                _PROFILE_CACHE.clear()
            _PROFILE_CACHE[key] = (mtime, data)
            return data
        except Exception:
            return None
    return None


def _virus_profile_info(canon, base, zh=False):
    """2026-12 新版病毒档案快照：静态页 + AI Summary + 病害/检疫/疫情/防控计数。

    与旧 _cross_db_info 的媒介/照片增量互补；只读已生成的 JSON，不额外调用模型。
    """
    _pi = _profile_index()
    ent = _pi["exact"].get(_profile_norm(canon)) or _pi["alias"].get(_profile_norm(canon))
    if not ent:
        return ""
    slug = (ent.get("s") or "").strip()
    data = _load_profile_json(slug) or {}
    label = (ent.get("n") or canon or "").strip()
    ictv = (ent.get("i") or "").strip()
    counts = data.get("counts") or ent.get("c") or {}
    tax = data.get("taxonomy") or {}
    genome = data.get("genome") or {}
    q = quote(label or ictv or canon)

    lines = []
    prof = f"{base}/viruspage/?name={q}"
    lines.append(f"- {'病毒档案' if zh else 'Virus profile'}: {prof}")
    if slug:
        lines.append(f"  {'稳定实体页' if zh else 'Stable entity page'}: {base}/virus/{slug}/")
    fam = tax.get("family") or ent.get("f") or ""
    gen = tax.get("genus") or ent.get("g") or ""
    if fam or gen:
        lines.append(f"  {'分类' if zh else 'Taxonomy'}: {' / '.join(x for x in (fam, gen) if x)}")
    if genome.get("type") or genome.get("length"):
        # genome 对象不记录 segment 数（CMV 等分节段病毒也没有 segments 字段），
        # 不要用缺失字段推断 "non-segmented"。
        seg = ''
        if genome.get("segments"):
            seg = ' · segmented'
        elif genome.get("segmented") is False:
            seg = ' · non-segmented'
        lines.append(
            f"  {'基因组' if zh else 'Genome'}: {genome.get('type') or '?'} · "
            f"{genome.get('length') or '?'} nt{seg} · "
            f"{counts.get('sequences', genome.get('n_full', 0))} sequence records")
    # Counts are deliberately quoted as attached facts; the model must not invent more.
    order = [
        ("sequences", "序列", "sequences"), ("hosts", "宿主", "hosts"),
        ("countries", "国家/地区", "countries"), ("primers", "引物", "primers"),
        ("structures", "结构", "structures"), ("photos", "照片", "photos"),
        ("diseases", "病害", "diseases"), ("symptoms", "症状", "symptoms"),
        ("regulations", "检疫记录", "quarantine records"),
        ("jurisdictions", "检疫辖区", "quarantine jurisdictions"),
        ("outbreaks", "疫情事件", "outbreak events"),
        ("control_strategies", "防控策略", "control strategies"),
        ("papers", "文献", "papers"),
    ]
    bits = []
    for key, zhl, enl in order:
        n = counts.get(key)
        if isinstance(n, int) and n:
            bits.append(f"{zhl} {n}" if zh else f"{enl} {n}")
    if bits:
        lines.append("  " + ("；" if zh else "; ").join(bits))
    ctry = data.get("countries_top") or []
    if ctry:
        lines.append(f"  {'主要国家' if zh else 'Top countries'}: "
                     + ", ".join(f"{c.get('iso3')} {c.get('count')}" for c in ctry[:5]))
    hosts = ((data.get("hosts") or {}).get("rows") or [])[:5]
    if hosts:
        lines.append(f"  {'主要宿主' if zh else 'Top hosts'}: "
                     + ", ".join(f"{h.get('host')} ({h.get('records', 0)})" for h in hosts))
    vectors = ((data.get("vectors") or {}).get("rows") or [])[:3]
    if vectors:
        lines.append(f"  {'传播媒介' if zh else 'Vectors'}: "
                     + ", ".join((v.get('vector') or '') for v in vectors if v.get('vector')))
    diseases = ((data.get("diseases") or {}).get("rows") or [])[:5]
    if diseases:
        lines.append(f"  {'关联病害' if zh else 'Diseases'}: "
                     + ", ".join((d.get('name') or '') for d in diseases if d.get('name')))
    regs = (data.get("regulations") or {})
    reg_rows = (regs.get("rows") or [])[:5]
    if reg_rows:
        groups = ", ".join(f"{g[0]} {g[1]}" for g in (regs.get("groups") or [])[:4])
        def _reg_label(r):
            year = r.get("year") or (str(r.get("effective_date") or "")[:4])
            bits = [r.get("jurisdiction") or r.get("iso3") or ""]
            if r.get("status_raw"):
                bits.append(str(r["status_raw"]))
            if r.get("authority"):
                bits.append(str(r["authority"]))
            if year:
                bits.append(str(year))
            return " / ".join(x for x in bits if x)
        lines.append(f"  {'检疫' if zh else 'Quarantine'}: {groups or 'recorded'}; "
                     + "; ".join(_reg_label(r) for r in reg_rows if r.get("jurisdiction")))
    outb = (data.get("outbreaks") or {})
    if outb.get("total"):
        lines.append(f"  {'疫情' if zh else 'Outbreaks'}: {outb.get('total')} event(s)")
        for r in (outb.get("rows") or [])[:2]:
            if r.get("title"):
                lines.append(f"    · {r.get('date') or ''} {r.get('country') or ''} {r.get('title')[:160]}")
    ctrl = (data.get("control") or {}).get("strategies") or []
    if ctrl:
        names = [(s.get("name_zh") if zh else s.get("name_en")) or s.get("name_zh") or s.get("name_en")
                 for s in ctrl[:5]]
        lines.append(f"  {'防控策略' if zh else 'Control'}: "
                     + ", ".join(n for n in names if n))
    summ = _load_ai_summary(slug, zh) if slug else None
    if summ and summ.get("answer"):
        excerpt = re.sub(r'\s+', ' ', summ["answer"]).strip()[:900]
        lines.append(
            f"  {'AI 综述' if zh else 'AI Summary'}: "
            f"{'可用' if zh else 'available'} ({summ.get('model') or 'pre-generated'}, "
            f"{summ.get('generated') or ''}); {'摘录' if zh else 'excerpt'}: {excerpt}")
    lines.append(
        f"  {'直达' if zh else 'Links'}: "
        f"{base}/diseases/?virus={q} · {base}/regulatory/?virus={q} · "
        f"{base}/alerts/?virus={q} · {base}/control/?q={q} · "
        f"{base}/photos/?q={q} · {base}/explore/")
    head = ("\n\n【2026-12 病毒档案快照——回答时优先引用；AI 综述摘录仅作背景，不要整段照抄】:\n" if zh
            else "\n\n[2026-12 virus profile snapshot — prefer these facts; use the AI Summary excerpt as background, do not copy it verbatim]:\n")
    return head + "\n".join(lines) + "\n"


def _virus_profile_blocks(canon, zh=False):
    """结构化卡片：检疫状态表 + 关联病害表（数据来自 virus_pages/<slug>.json）。"""
    _pi = _profile_index()
    ent = _pi["exact"].get(_profile_norm(canon)) or _pi["alias"].get(_profile_norm(canon))
    if not ent:
        return []
    data = _load_profile_json((ent.get("s") or "").strip()) or {}
    out = []
    regs = ((data.get("regulations") or {}).get("rows") or [])[:6]
    if regs:
        rows = []
        for r in regs:
            year = r.get("year") or (str(r.get("effective_date") or "")[:4])
            rows.append([
                r.get("jurisdiction") or r.get("iso3") or "",
                r.get("status_raw") or r.get("status_group") or "",
                r.get("authority") or "",
                str(year or ""),
            ])
        out.append({
            "type": "table",
            "title": "检疫状态 / Quarantine status" if zh else "Quarantine status",
            "columns": ["辖区 / Jurisdiction", "状态 / Status", "机构 / Authority", "年份 / Year"]
                       if zh else ["Jurisdiction", "Status", "Authority", "Year"],
            "rows": rows,
        })
    diseases = ((data.get("diseases") or {}).get("rows") or [])[:6]
    if diseases:
        rows = []
        for d in diseases:
            rows.append([
                d.get("name") or "",
                d.get("confidence") or "",
                str(d.get("n_supported") or d.get("n_candidate") or ""),
            ])
        out.append({
            "type": "table",
            "title": "关联病害 / Linked diseases" if zh else "Linked diseases",
            "columns": ["病害 / Disease", "置信 / Confidence", "证据 / Evidence"]
                       if zh else ["Disease", "Confidence", "Evidence"],
            "rows": rows,
        })
    return out


def _cross_db_info(canons, base, zh=False):
    """媒介-宿主 + 症状照片 + 站内深链，一次取齐供 AI 回填。"""
    import re as _re
    from urllib.parse import quote as _q
    vidx = _build_vector_index()
    _build_media_indexes()
    lines = []
    for c in canons[:3]:
        v = vidx.get(c)
        if v:
            vectors, modes, hosts, dois = [], [], [], []
            for r in (v.get('relationships') or [])[:10]:
                for key, bag, cap in (('vector', vectors, 6), ('host', hosts, 5)):
                    val = (r.get(key) or '').strip()
                    if val and val not in bag and len(bag) < cap:
                        bag.append(val)
                m = (r.get('transmission_mode') or r.get('transmission_category') or '').strip()
                if m and m not in modes and len(modes) < 3:
                    modes.append(m)
                for dk in ('doi_insect', 'doi_transmission'):
                    for one in _re.split(r'[;；,，\s]+', (r.get(dk) or '').strip()):
                        if one.startswith('http') and one not in dois and len(dois) < 2:
                            dois.append(one)
            seg = f"- {'媒介-宿主库' if zh else 'Vector-host DB'} | {c}"
            ictv = (v.get('ictv_name') or '').strip()
            if ictv and ictv != c:
                seg += f" ({ictv})"
            lines.append(seg + ":")
            if vectors:
                lines.append(f"  {'传播介体' if zh else 'vectors'}: {'; '.join(vectors)}")
            if modes:
                lines.append(f"  {'传播方式' if zh else 'transmission'}: {'; '.join(modes)}")
            if hosts:
                lines.append(f"  {'宿主(部分)' if zh else 'hosts (examples)'}: {'; '.join(hosts)}")
            if dois:
                lines.append(f"  {'证据' if zh else 'evidence'}: {'; '.join(dois)}")
        photos = _PHOTO_INDEX.get(c) or []
        sympt = _SYMPTOM_INDEX.get(c) or []
        if photos or sympt:
            lines.append(f"- {'症状照片库' if zh else 'Symptom records'} | {c}:")
            for ph in photos[:2]:
                url = ph['thumb']
                if url and not url.startswith('http'):
                    url = base + '/' + url.lstrip('/')
                if url:
                    lines.append(f"  {'照片' if zh else 'photo'}: {url}"
                                 + (f" ({ph['caption']})" if ph['caption'] else ''))
            if sympt:
                lines.append(f"  {'典型症状' if zh else 'typical symptoms'}: {' | '.join(sympt[:3])}")
    if canons:
        # 深链用档案里的常用名（TYLCV），不要只用 ICTV 双名（Begomovirus coheni）：
        # /diseases/、/photos/、/relations/ 的检索引擎对常用名命中率更高。
        _pi = _profile_index()
        _ent = (_pi["exact"].get(_profile_norm(canons[0]))
                or _pi["alias"].get(_profile_norm(canons[0])))
        q = _q((_ent or {}).get("n") or canons[0])
        # 2026-12 路由：/explorer/ 已退役并由 /explore/ 维度枢纽取代；
        # 单病毒内容统一进 /viruspage/，媒介-宿主统一在 /relations/。
        links = [('引物检索', 'Primers search', f'{base}/primers/search?q={q}'),
                 ('病毒档案（含 AI 综述）', 'Virus profile (AI summary)', f'{base}/viruspage/?name={q}'),
                 ('按维度探索', 'Explore by dimension', f'{base}/explore/'),
                 ('媒介-宿主', 'Virus-host-vector', f'{base}/relations/?q={q}'),
                 ('病害', 'Diseases', f'{base}/diseases/?virus={q}'),
                 ('检疫状态', 'Quarantine status', f'{base}/regulatory/?virus={q}'),
                 ('疫情事件', 'Outbreak events', f'{base}/alerts/?virus={q}'),
                 ('防控措施', 'Control measures', f'{base}/control/?q={q}'),
                 ('症状照片', 'Symptom photos', f'{base}/photos/?q={q}'),
                 ('知识库', 'Knowledge base', f'{base}/knowledge/?aq={q}')]
        if zh:
            lines.append("- 站内深链（回答末尾请附“相关页面直达：”一节，逐字列出以下网址）:")
            lines += [f"  {a}: {u}" for a, _, u in links]
        else:
            lines.append("- Deep links (end your reply with a 'Relevant pages:' section quoting these URLs verbatim):")
            lines += [f"  {b}: {u}" for _, b, u in links]
    if not lines:
        return ""
    head = ("\n\n【跨库记录——请与引物/知识数据一并引用】:\n" if zh
            else "\n\n[Cross-database records — cite these alongside the primers/knowledge data]:\n")
    return head + "\n".join(lines) + "\n"


# ── /api/chat 结构化数据块（卡片 / 柱状条 / 表格 / 文献）──
# 与文本回答并列返回给悬浮窗。全部由库内已查到的数据拼成（不经过 LLM），
# 前端按 type 渲染；字段缺失就跳过，不补造数字。
def _block_species(sp, r, primer_pairs, base, zh):
    from urllib.parse import quote as _q
    q = _q(sp, safe='')
    unknown = '未知' if zh else 'n/a'
    # 库里部分行把缺失值存成字符串 "None"/"nan"，统一当空处理。
    def clean(v):
        if v is None:
            return ''
        s = str(v).strip()
        return '' if s.lower() in ('none', 'null', 'nan', 'n/a', '-', '?') else s
    genus = clean(r.get('genus'))
    family = clean(r.get('family'))
    genome = clean(r.get('genome_length'))
    fields = [
        {'label': '属' if zh else 'Genus', 'value': genus or unknown},
        {'label': '科' if zh else 'Family', 'value': family or unknown},
    ]
    if genome:
        fields.append({'label': '基因组' if zh else 'Genome', 'value': f'{genome} nt'})
    if primer_pairs:
        fields.append({'label': '引物对' if zh else 'Primer pairs', 'value': f'{primer_pairs:,}'})
    return {
        'type': 'species',
        'title': sp,
        'subtitle': ' · '.join(x for x in [genus, family] if x),
        'fields': fields,
        'links': [
            {'label': '引物检索' if zh else 'Primers', 'href': f'{base}/primers/search?q={q}'},
            {'label': '病毒档案' if zh else 'Virus profile', 'href': f'{base}/viruspage/?name={q}'},
            {'label': '按维度探索' if zh else 'Explore', 'href': f'{base}/explore/'},
            {'label': '病害' if zh else 'Diseases', 'href': f'{base}/diseases/?virus={q}'},
            {'label': '检疫' if zh else 'Quarantine', 'href': f'{base}/regulatory/?virus={q}'},
            {'label': '媒介-宿主' if zh else 'Vector-host', 'href': f'{base}/relations/?q={q}'},
            {'label': '症状照片' if zh else 'Photos', 'href': f'{base}/photos/?q={q}'},
            {'label': '文献' if zh else 'Literature', 'href': f'{base}/literature/?search={q}'},
        ],
    }


def _block_bars(title, counts, limit=8):
    items = []
    skip = {'', 'none', 'null', 'nan', 'n/a', '-', '?'}
    try:
        pairs = sorted((counts or {}).items(), key=lambda kv: (-(kv[1] or 0), str(kv[0])))
    except Exception:
        pairs = []
    for k, v in pairs:
        label = str(k).strip() if k is not None else ''
        if label.lower() in skip:
            continue
        try:
            num = int(v)
        except (TypeError, ValueError):
            continue
        items.append({'label': label, 'value': num})
        if len(items) >= limit:
            break
    return {'type': 'bars', 'title': title, 'items': items} if items else None


def _block_primer_table(rows, zh):
    out = []
    for t in (rows or [])[:5]:
        parts = []
        if t.get('fwd_sequence'):
            parts.append('F ' + str(t['fwd_sequence']))
        if t.get('rev_sequence'):
            parts.append('R ' + str(t['rev_sequence']))
        if t.get('probe_sequence'):
            parts.append('P ' + str(t['probe_sequence']))
        score = t.get('overall_score')
        out.append([
            t.get('primer_type') or '',
            '\n'.join(parts),
            str(t.get('product_size') or '?'),
            (f"{score} · {t.get('recommendation')}" if score is not None else ''),
        ])
    if not out:
        return None
    return {
        'type': 'table',
        'title': 'Top 引物' if zh else 'Top primers',
        'columns': ['类型' if zh else 'Type', '序列' if zh else 'Sequence', 'bp',
                    '评分' if zh else 'Score'],
        'rows': out,
        'mono': [1],
    }


def _block_site_stats(ref_species, ref_families, primer_species, primer_pairs, zh):
    n = lambda v: f'{int(v):,}' if isinstance(v, (int, float)) else str(v)
    return {
        'type': 'stats',
        'title': '站点数据' if zh else 'Site data',
        'items': [
            {'label': '参考库物种' if zh else 'Reference species', 'value': n(ref_species)},
            {'label': '参考库科' if zh else 'Reference families', 'value': n(ref_families)},
            {'label': '引物覆盖物种' if zh else 'Primer species', 'value': n(primer_species)},
            {'label': '引物对' if zh else 'Primer pairs', 'value': n(primer_pairs)},
        ],
    }


def _cross_db_blocks(canons, base, zh=False):
    """媒介-宿主字段卡 + 症状照片卡（索引已缓存，不重复读盘）。"""
    vidx = _build_vector_index()
    _build_media_indexes()
    out = []
    for c in canons[:1]:
        v = vidx.get(c)
        if v:
            vectors, modes, hosts = [], [], []
            for rel in (v.get('relationships') or [])[:10]:
                for key, bag, cap in (('vector', vectors, 6), ('host', hosts, 5)):
                    val = (rel.get(key) or '').strip()
                    if val and val not in bag and len(bag) < cap:
                        bag.append(val)
                m = (rel.get('transmission_mode') or rel.get('transmission_category') or '').strip()
                if m and m not in modes and len(modes) < 3:
                    modes.append(m)
            fields = []
            if vectors:
                fields.append({'label': '介体' if zh else 'Vectors', 'value': '; '.join(vectors)})
            if modes:
                fields.append({'label': '传播方式' if zh else 'Transmission', 'value': '; '.join(modes)})
            if hosts:
                fields.append({'label': '宿主' if zh else 'Hosts', 'value': '; '.join(hosts)})
            if fields:
                out.append({'type': 'fields', 'title': '媒介与宿主' if zh else 'Vector & host',
                            'subtitle': c, 'fields': fields})
        items = []
        for ph in (_PHOTO_INDEX.get(c) or [])[:3]:
            thumb = (ph.get('thumb') or '').strip()
            full = (ph.get('full') or '').strip() or thumb
            if not thumb:
                continue
            if not thumb.startswith('http'):
                thumb = base + '/' + thumb.lstrip('/')
            if full and not full.startswith('http'):
                full = base + '/' + full.lstrip('/')
            items.append({'thumb': thumb, 'href': full or thumb,
                          'caption': (ph.get('caption') or '')[:60]})
        if items:
            out.append({'type': 'photos', 'title': '症状照片' if zh else 'Symptom photos',
                        'items': items})
    return out


def _block_papers(species_name, zh, limit=3):
    """相关文献卡：走文献追踪站本机接口，失败即跳过。"""
    try:
        import requests as _rq
        rr = _rq.get(LIT_SEARCH_URL, params={'search': species_name, 'limit': limit}, timeout=1.5)
        if rr.status_code != 200:
            return None
        papers = (rr.json() or {}).get('papers') or []
    except Exception:
        return None
    items = []
    for p in papers:
        title = (p.get('title') or '').strip()
        if not title:
            continue
        doi = (p.get('doi') or '').strip()
        href = ('https://doi.org/' + doi) if doi else (p.get('url') or '')
        items.append({
            'title': title,
            'year': str(p.get('year') or ''),
            'journal': (p.get('journal') or '')[:80],
            'author': (p.get('first_author') or '')[:60],
            'doi': doi,
            'href': href,
        })
        if len(items) >= limit:
            break
    return {'type': 'papers', 'title': '相关文献' if zh else 'Related papers',
            'items': items, 'badgeUnit': '篇' if zh else 'papers'} if items else None


# Flask 可能未安装
try:
    from flask import Flask, request, jsonify, render_template_string, g, send_file
    FLASK_AVAILABLE = True
except ImportError:
    FLASK_AVAILABLE = False

# ── 跨模块索引（P0/P1）：结构 / PV-miRNA / 1KP / EVE / 宿主基因 / 系统发育 ──
# 全部按需加载、按 mtime 缓存；只向提示词输出计数/样例/链接，不塞整表。
_MODULE_CACHE = {"stamp": {}, "data": {}}
_MODULE_FILES = {
    'structures': ('src/tools/uniprot_structures/structures_index.tsv',),
    'onekp': ('src/tools/onekp_virus/all_viruses.best.summary.tsv',),
    'pamir': ('/opt/pamirdb/data/predictions_v7_annotated.json',
              'src/tools/pamirdb/data/predictions_v7_annotated.json'),
    'eve': ('src/web/site/eve/data/eve_landscape.json',),
    'phylo': ('src/web/site/phylo/molecular/families/family_index.json',),
}
_GENE_FILES = (
    ('NLR', 'src/web/site/genes/data/NLR_all_genes.tsv'),
    ('sRNA', 'src/web/site/genes/data/sRNA_all_genes.tsv'),
    ('UPS', 'src/web/site/genes/data/UPS_all_genes.tsv'),
    ('miRNA', 'src/web/site/genes/data/miRNA_genes.tsv'),
)
# 宿主俗名 → 基因库 Species（只收录基因文件里出现的作物/模式植物）
_HOST_ALIASES = {
    'arabidopsis': 'Arabidopsis thaliana', 'thale cress': 'Arabidopsis thaliana', '拟南芥': 'Arabidopsis thaliana',
    'tomato': 'Solanum lycopersicum', '番茄': 'Solanum lycopersicum', '西红柿': 'Solanum lycopersicum',
    'pepper': 'Capsicum annuum', '辣椒': 'Capsicum annuum',
    'cucumber': 'Cucumis sativus', '黄瓜': 'Cucumis sativus',
    'melon': 'Cucumis melo', '甜瓜': 'Cucumis melo',
    'watermelon': 'Citrullus lanatus', '西瓜': 'Citrullus lanatus',
    'tobacco': 'Nicotiana tabacum', '烟草': 'Nicotiana tabacum',
    'rice': 'Oryza sativa', '水稻': 'Oryza sativa',
    'maize': 'Zea mays', 'corn': 'Zea mays', '玉米': 'Zea mays',
    'wheat': 'Triticum aestivum', '小麦': 'Triticum aestivum',
    'potato': 'Solanum tuberosum', '马铃薯': 'Solanum tuberosum', '土豆': 'Solanum tuberosum',
    'soybean': 'Glycine max', '大豆': 'Glycine max',
    'grape': 'Vitis vinifera', '葡萄': 'Vitis vinifera',
    'citrus': 'Citrus', '柑橘': 'Citrus',
    'banana': 'Musa', '香蕉': 'Musa',
    'apple': 'Malus domestica', '苹果': 'Malus domestica',
    'cotton': 'Gossypium', '棉花': 'Gossypium',
    'lettuce': 'Lactuca sativa', '莴苣': 'Lactuca sativa',
    'carrot': 'Daucus carota', '胡萝卜': 'Daucus carota',
    'strawberry': 'Fragaria', '草莓': 'Fragaria',
    'barley': 'Hordeum vulgare', '大麦': 'Hordeum vulgare',
    'sorghum': 'Sorghum bicolor', '高粱': 'Sorghum bicolor',
}

# 模块使用说明 + 无记录时的引导（P2）：所有 persona 共用，避免模型编造数据。
MODULE_USAGE_GUIDE = """

[MODULE USAGE & FALLBACK RULES — use for "how do I use it" / "where can I find ..." questions; never invent records]
Routing note (2026-12): /explorer/ is retired and 301s to /explore/. Never send users to /explorer/, /species/, or /vector/; use /viruspage/, /explore/, /relations/ instead.
Explore & profiles:
- /explore/ dimension hub (country /explore/countries/, time /explore/time/, host /explore/hosts/, molecular type /explore/genome/, genome structure /explore/structure/, symptom /explore/symptoms/, taxonomy /explore/taxonomy/, vector /explore/vectors/, transmission /explore/transmission/, control /explore/control/); /viruspage/ per-virus dossier (overview, sequence, genome map, diseases, regulation, control, photos, AI Summary); /virus/<slug>/ stable citable entity page; /virus360/ cross-module virus aggregation; /taxa/ family/genus/species pages; /viralzone/ ViralZone factsheets.
Sequences & structures:
- /reference/ reference genomes (segmented /reference/segmented.html, non-segmented /reference/nonsegmented.html, download /reference/download.html, submit /reference/submit.html); /reference/protein/ reference protein catalogue; /features/ residue features + RNA secondary structure; /structures3d/ structure atlas + 3D viewer (/structures3d/atlas/, /structures3d/vad.html, /structures3d/lite.html); /scanfold/ ScanFold RNA structure scan; /tools/walrus/app/index.html virus-genetics workbench; /tools/evolution/ TreeTime dating + migration map; /variants/ legacy variation dashboard; /phylo/ ICTV taxonomy tree + ML trees (/phylo/molecular/families/); /eve/ EVE landscape; /task-center/ cross-tool job center.
Diseases & relations:
- /diseases/ curated virus-disease links (dossier /diseases/dossier.html?disease=<id>); /explore/symptoms/#differential symptom differential; /photos/ symptom photos; /relations/ virus-host-vector triplets (/relations/host/, /relations/vector/, /relations/mode/).
Control & regulation:
- /alerts/ outbreak events; /regulatory/ quarantine status; /qpd/ QPD benchmark; /country/ country/region view; /control/ control measures; /genes/ resistance genes & sRNAs (/genes/chem/ antiviral chemistry, /genes/gene_browser.html immune browser, #mirna miRNA targets); /primers/ detection primers (also /primers/vhir, /primers/consensus, /primers/lamp); /pamirdb/ PV-miRNA predictions; /docking/ compound-protein docking.
Identification & annotation:
- /identify/ virus identification (job-based); /sra/ SRA surveillance (/sra/virus); /onekp/ 1KP virome; /serratus/ Serratus discovery; /workflow/ analysis workflow; /orfann/ ORF & protein annotation; /protein_annotation/ protein annotation DB; /ncbisub/ NCBI submission; /tools/wasm-consensus/ consensus genome; /tools/sdt/ sequence demarcation; /tools/phylo/ phylogeny & synteny.
Knowledge & data quality:
- /literature/ literature tracker; /knowledge/ RAG Q&A; /evidence/ evidence records; /litmin/ literature evidence; /resources.html external resources; /help/ per-module guides; /coverage/ coverage audit; /numbers.html numbers ledger; /compare/databases.html database comparison; /api/v1 API catalog; /dev/ developer console.
Answer patterns:
- "Does virus X have <module> records?" -> use the attached cross-module lines; if a line says no record, say so and link the module.
- "How many <module> records?" -> quote only attached numbers; otherwise direct the user to the module page for live counts.
- "How do I ...?" -> one short workflow plus the direct URL.
- "Where is ...?" -> answer with the exact module path from this list; never say a listed module does not exist.
- For a virus, prefer the attached profile snapshot: profile URL, AI Summary availability, diseases, quarantine jurisdictions, outbreaks, control, photos and literature counts. Point users to /viruspage/?name=<name> for the full dossier and /explore/ for cross-virus dimensions.
- Quote module paths exactly as listed (e.g., /help/, /resources.html); never prepend or invent a domain name.
- Never fabricate counts, PDB IDs, DOI/titles, or species assignments.
"""


def _module_path(rel):
    p = Path(rel)
    if p.is_absolute():
        return p if p.exists() else None
    for cand in _pipeline_candidates(rel):
        if cand.exists():
            return cand
    return None


def _module_paths(key):
    rels = [rel for _, rel in _GENE_FILES] if key == 'genes' else (_MODULE_FILES.get(key) or ())
    out = []
    for rel in rels:
        p = _module_path(rel)
        if p is not None:
            out.append(p)
    return out


def _cached_module(key, loader):
    paths = _module_paths(key)
    if not paths:
        return None
    try:
        stamp = tuple((str(p), p.stat().st_mtime) for p in paths)
    except OSError:
        return None
    if _MODULE_CACHE['stamp'].get(key) == stamp:
        return _MODULE_CACHE['data'].get(key)
    try:
        data = loader(paths)
    except Exception as e:
        try:
            logging.getLogger(__name__).warning('[api/chat] module load failed: %s', type(e).__name__)
        except Exception:
            pass
        return None
    _MODULE_CACHE['stamp'][key] = stamp
    _MODULE_CACHE['data'][key] = data
    return data


def _load_structures(paths):
    import csv
    import re as _re
    idx = {}
    with open(paths[0], encoding='utf-8', errors='ignore') as f:
        for row in csv.DictReader(f, delimiter='\t'):
            org = (row.get('organism') or '').strip()
            if not org:
                continue
            # 去掉 (strain ...) / (isolate ...) / (CMV) 等括号后缀，按物种汇总
            name = _re.sub(r'\([^)]*\)', ' ', org)
            name = _re.sub(r'\s+', ' ', name).strip(' ,;') or org
            e = idx.setdefault(name.lower(), {'name': name, 'n': 0, 'pdb_rows': 0, 'pdb': [],
                                             'afdb': 0, 'rvpsd': 0, 'self': 0, 'bfvd': 0})
            e['n'] += 1
            pdb = (row.get('pdb_ids') or '').strip()
            if pdb:
                e['pdb_rows'] += 1
                for tok in _re.split(r'[;,\s]+', pdb):
                    if tok and tok not in e['pdb']:
                        e['pdb'].append(tok)
            if (row.get('afdb_model') or '').strip():
                e['afdb'] += 1
            if (row.get('rvpsd_model') or '').strip():
                e['rvpsd'] += 1
            if (row.get('selffold_model') or '').strip():
                e['self'] += 1
            if (row.get('bfvd_cluster') or '').strip():
                e['bfvd'] += 1
    for e in idx.values():
        e['pdb_sample'] = sorted(e['pdb'])[:3]
        e.pop('pdb', None)
    return idx


def _load_onekp(paths):
    import csv
    by_ictv = {}
    alias = {}
    with open(paths[0], encoding='utf-16', errors='ignore') as f:
        for row in csv.DictReader(f, delimiter='\t'):
            adjusted = (row.get('Adjusted_Species') or '').strip()
            ictv = (row.get('Species_ICTV') or '').strip() or adjusted
            if not ictv:
                continue
            sample = (row.get('Sample') or '').strip()
            e = by_ictv.setdefault(ictv.lower(), {'name': ictv, 'samples': set(), 'max_cov': 0.0})
            if sample:
                e['samples'].add(sample)
            try:
                e['max_cov'] = max(e['max_cov'], float(row.get('Rep_Coverage(%)') or 0))
            except (TypeError, ValueError):
                pass
            if adjusted:
                alias[adjusted.lower()] = ictv.lower()
    for e in by_ictv.values():
        samples = e.pop('samples')
        e['n'] = len(samples)
        e['sample_sample'] = sorted(samples)[:3]
    idx = dict(by_ictv)
    for a, c in alias.items():
        if c in by_ictv:
            idx.setdefault(a, by_ictv[c])
    return idx


def _load_pamir(paths):
    import json as _json
    d = _json.loads(paths[0].read_text(encoding='utf-8'))
    idx = {}
    for r in (d.get('results') or []):
        name = (r.get('target_virus_name') or '').strip()
        if not name:
            continue
        e = idx.setdefault(name.lower(), {'name': name,
                                          'family': (r.get('target_virus_family') or '').strip(),
                                          'n': 0, 'top': []})
        e['n'] += 1
        if len(e['top']) < 2:
            e['top'].append({'mirna': (r.get('mirna_id') or '').strip(),
                             'level': (r.get('consensus_level') or '').strip()})
    return idx


def _load_eve(paths):
    import json as _json
    d = _json.loads(paths[0].read_text(encoding='utf-8'))
    idx = {}
    for t in (d.get('virus_taxa') or []):
        name = (t.get('n') or '').strip()
        if not name:
            continue
        idx[name.lower()] = {'name': name, 'loci': t.get('l') or 0,
                             'host_families': t.get('hf') or 0,
                             'top': (t.get('top') or [])[:3]}
    return idx


def _load_phylo(paths):
    import json as _json
    d = _json.loads(paths[0].read_text(encoding='utf-8'))
    idx = {}
    for f in (d.get('families') or []):
        fam = (f.get('family') or '').strip()
        if fam:
            idx[fam.lower()] = {'name': fam, 'nTrees': f.get('nTrees') or 0,
                                'mslSpecies': f.get('mslSpecies') or 0}
    return idx


def _load_gene_hosts(_paths=None):
    import csv
    idx = {}
    for cat, rel in _GENE_FILES:
        p = _module_path(rel)
        if p is None:
            continue
        try:
            with open(p, encoding='utf-8', errors='ignore') as f:
                for row in csv.DictReader(f, delimiter='\t'):
                    sp = (row.get('Species') or '').strip()
                    if not sp:
                        continue
                    e = idx.setdefault(sp.lower(), {'name': sp, 'NLR': 0, 'sRNA': 0,
                                                    'UPS': 0, 'miRNA': 0})
                    e[cat] += 1
        except Exception:
            continue
    return idx


def _detect_hosts(msg):
    low = (msg or '').lower()
    found = []
    for alias, sp in _HOST_ALIASES.items():
        if any('\u4e00' <= ch <= '\u9fff' for ch in alias):
            hit = alias in low
        else:
            hit = bool(re.search(r'(?<![a-z])' + re.escape(alias) + r'(?![a-z])', low))
        if hit and sp not in found:
            found.append(sp)
    return found


def _match_species_entry(idx, sp, aliases):
    if not idx or not sp:
        return None
    low = sp.lower()
    if low in idx:
        return idx[low]
    cands = [low]
    for a, lst in aliases.items():
        if sp in lst and len(a) >= 5:
            cands.append(a)
    seen = set()
    uniq = []
    for c in sorted(cands, key=len, reverse=True):
        if c not in seen:
            seen.add(c)
            uniq.append(c)
    best = None
    for c in uniq:
        if len(c) < 5:
            continue
        for k, e in idx.items():
            short = k.split('(')[0].strip()
            if c == short or c in short or (len(short) >= 5 and short in c):
                score = len(c)
                if best is None or score > best[0]:
                    best = (score, e)
    return best[1] if best else None


def _match_host_entry(idx, host):
    if not idx or not host:
        return None
    h = host.lower()
    if h in idx:
        return idx[h]
    for k, e in idx.items():
        if k.startswith(h):
            return e
    return None


# 属/科级兜底：拉丁属名（Tobamovirus）/科名（Geminiviridae）整词匹配。
# (?<![A-Za-z]) / (?![a-z]) 防止 "tobamoviruses"、物种名末尾 "...virus" 误命中。
_GENUS_LATIN_RE = re.compile(r'(?<![A-Za-z])([A-Za-z]{3,}virus)(?![a-z])')
_FAMILY_LATIN_RE = re.compile(r'(?<![A-Za-z])([A-Za-z]{3,}viridae)(?![a-z])')


def _resolve_genus_family(msg, c):
    """未命中物种时的属/科级兜底：拉丁或中文属名/科名 → 经 taxonomy 库验证。
    返回 {'genus','family','n_species','n_with_primers','top'}，无命中返回 None。"""
    _, zh_genus, zh_family = _scan_zh_names(msg)
    genus = zh_genus
    family = zh_family
    low = (msg or '').lower()
    if not genus:
        m = _GENUS_LATIN_RE.search(low)
        if m:
            genus = m.group(1)
    if not family:
        m = _FAMILY_LATIN_RE.search(low)
        if m:
            family = m.group(1)
    if genus and not family:
        c.execute("SELECT family FROM taxonomy WHERE lower(genus)=lower(?) "
                  "AND COALESCE(family,'')!='' LIMIT 1", (genus,))
        row = c.fetchone()
        family = row[0] if row else None
    if genus:
        c.execute("SELECT genus FROM taxonomy WHERE lower(genus)=lower(?) "
                  "AND COALESCE(genus,'')!='' LIMIT 1", (genus,))
        row = c.fetchone()
        genus = row[0] if row else None
    if family:
        c.execute("SELECT family FROM taxonomy WHERE lower(family)=lower(?) LIMIT 1", (family,))
        row = c.fetchone()
        family = row[0] if row else None
    if not genus and not family:
        return None
    col, val = ('family', family) if family else ('genus', genus)
    c.execute(f"SELECT COUNT(DISTINCT species_name) FROM taxonomy WHERE lower({col})=lower(?)", (val,))
    n_species = c.fetchone()[0]
    c.execute(f"""SELECT t.species_name, COUNT(p.primer_id) n FROM taxonomy t
                  JOIN primers p ON p.species_name = t.species_name
                  WHERE lower(t.{col})=lower(?)
                  GROUP BY t.species_name ORDER BY n DESC, t.species_name LIMIT 5""", (val,))
    top = c.fetchall()
    c.execute(f"""SELECT COUNT(DISTINCT species_name) FROM taxonomy
                  WHERE lower({col})=lower(?) AND species_name IN
                  (SELECT DISTINCT species_name FROM primers)""", (val,))
    n_with_primers = c.fetchone()[0]
    return {'genus': genus, 'family': family, 'n_species': n_species,
            'n_with_primers': n_with_primers, 'top': top}


def _genus_family_grounding(gf, base, zh):
    """属/科级查询的接地文本 + 结构化卡片（计数全部来自 taxonomy/primers 实查）。"""
    g, f = gf.get('genus'), gf.get('family')
    if zh:
        body = [f"- 属/科级记录：属 {g or 'n/a'} / 科 {f or 'n/a'}；"
                f"库内物种 {gf['n_species']} 种，其中 {gf['n_with_primers']} 种有引物"]
        if gf.get('top'):
            body.append("  引物最多的物种：" + "，".join(f"{nm}（{n} 对）" for nm, n in gf['top']))
    else:
        body = [f"- Genus/family record: genus {g or 'n/a'} / family {f or 'n/a'}; "
                f"{gf['n_species']} species in taxonomy, {gf['n_with_primers']} with primers"]
        if gf.get('top'):
            body.append("  species with most primers: "
                        + ", ".join(f"{nm} ({n} pairs)" for nm, n in gf['top']))
    from urllib.parse import quote as _q
    # 物种规范名以属名开头，引物检索用属名才能 LIKE 命中；科名兜底给科级树/文献用
    q = _q(g or f, safe='')
    fields = []
    if g:
        fields.append({'label': '属' if zh else 'Genus', 'value': g})
    if f:
        fields.append({'label': '科' if zh else 'Family', 'value': f})
    fields.append({'label': '库内物种' if zh else 'Species in DB', 'value': str(gf['n_species'])})
    fields.append({'label': '有引物物种' if zh else 'With primers',
                   'value': str(gf['n_with_primers'])})
    block = {'type': 'fields', 'title': '属/科记录' if zh else 'Genus/family',
             'subtitle': ' · '.join(x for x in [g, f] if x), 'fields': fields,
             'links': [
                 {'label': '引物检索' if zh else 'Primers search',
                  'href': f'{base}/primers/search?q={q}'},
                 {'label': '科级树' if zh else 'Family trees',
                  'href': f'{base}/phylo/molecular/families/'},
                 {'label': '文献' if zh else 'Literature', 'href': f'{base}/literature/'},
             ]}
    text = ("\n\n[Genus/family records — authoritative counts; never invent numbers]:\n"
            + "\n".join(body) + "\n")
    return text, block


def _module_snapshot(sp, family, user_msg, base, zh=False):
    """返回 {'text': str, 'blocks': [...]}；sp 为空时只处理宿主基因。"""
    aliases = _build_species_aliases() if sp else {}
    fam = (family or '').strip()
    lines = []
    fields = []
    links = []

    def add_link(en, zhl, path):
        links.append({'label': zhl if zh else en, 'href': base + path})

    if sp:
        idx = _cached_module('structures', _load_structures)
        e = _match_species_entry(idx, sp, aliases)
        if e:
            fields.append({'label': '3D 结构' if zh else '3D structures',
                           'value': (f"{e['n']} 条记录" if zh else f"{e['n']} entries")})
            fields.append({'label': '结构来源' if zh else 'Structure sources',
                           'value': (f"BFVD={e['bfvd']} · PDB={e['pdb_rows']} · "
                                     f"AFDB={e['afdb']} · RVPSD={e['rvpsd']}")})
            line = (f"- 3D structures: {e['n']} entries ({e['name']}; BFVD {e['bfvd']}, "
                    f"PDB {e['pdb_rows']}, AlphaFoldDB {e['afdb']}, RVPSD {e['rvpsd']})")
            if e.get('pdb_sample'):
                line += f"; PDB examples: {', '.join(e['pdb_sample'])}"
            lines.append(line)
            add_link('3D structures', '3D 结构', '/structures3d/atlas/')
        else:
            lines.append(f"- 3D structures: no record for {sp} (module /structures3d/atlas/)")

        idx = _cached_module('pamir', _load_pamir)
        e = _match_species_entry(idx, sp, aliases)
        if e:
            fields.append({'label': 'PV-miRNA' if zh else 'PV-miRNA',
                           'value': f"{e['n']} predictions"})
            tops = ', '.join(f"{t['mirna']} ({t['level']})" for t in e['top'] if t.get('mirna'))
            lines.append(f"- PV-miRNA: {e['n']} predicted miRNA-virus pair(s)"
                         + (f"; top: {tops}" if tops else ""))
            add_link('PV-miRNA', 'PV-miRNA', '/pamirdb/')
        else:
            lines.append(f"- PV-miRNA: no prediction for {sp} (module /pamirdb/)")

        idx = _cached_module('onekp', _load_onekp)
        e = _match_species_entry(idx, sp, aliases)
        if e:
            fields.append({'label': '1KP' if zh else '1KP', 'value': f"{e['n']} sample(s)"})
            line = f"- 1KP virome: detected in {e['n']} transcriptome sample(s)"
            if e.get('sample_sample'):
                line += f"; e.g. {', '.join(e['sample_sample'])}"
            lines.append(line)
            add_link('1KP virome', '1KP 病毒组', '/onekp/')
        else:
            lines.append(f"- 1KP virome: no detection record for {sp} (module /onekp/)")

    # EVE / 科级树按 family 联动：物种级与属科级兜底（sp 为空、仅 fam）共用
    if fam:
        idx = _cached_module('eve', _load_eve)
        e = (idx or {}).get(fam.lower())
        if e:
            fields.append({'label': 'EVE' if zh else 'EVE', 'value': f"{e['loci']:,} loci"})
            tops = ', '.join(f"{n} {v:,}" for n, v in (e.get('top') or [])[:3])
            lines.append(f"- Plant EVE: {e['loci']:,} loci in {e['name']} across "
                         f"{e['host_families']} host families" + (f"; top hosts: {tops}" if tops else ""))
            add_link('Plant EVE', '植物 EVE', '/eve/')
        else:
            lines.append(f"- Plant EVE: no record for family {fam} (module /eve/)")

        idx = _cached_module('phylo', _load_phylo)
        e = (idx or {}).get(fam.lower())
        if e:
            fields.append({'label': 'Phylogeny' if zh else 'Phylogeny',
                           'value': f"{e['nTrees']} tree(s)"})
            lines.append(f"- Phylogeny: {e['nTrees']} official ML tree(s) for {e['name']}; "
                         f"page /phylo/molecular/families/")
            add_link('Family trees', '科级树', '/phylo/molecular/families/')
        else:
            lines.append(f"- Phylogeny: no official tree for family {fam} yet (page /phylo/molecular/families/)")

    host_msg = user_msg
    if sp and aliases:
        # 先清掉已解析病毒的别名，避免 "Cucumber mosaic virus" 里的 cucumber 被当成宿主
        low = (host_msg or '').lower()
        for a in sorted((a for a, lst in aliases.items() if sp in lst and len(a) >= 4),
                        key=len, reverse=True):
            if a in low:
                low = low.replace(a, ' ')
        host_msg = low
    hosts = _detect_hosts(host_msg)
    if hosts:
        idx = _cached_module('genes', _load_gene_hosts)
        for host in hosts[:1]:
            e = _match_host_entry(idx, host)
            if e:
                fields.append({'label': '宿主基因' if zh else 'Host genes',
                               'value': f"NLR {e['NLR']:,} · sRNA {e['sRNA']:,} · "
                                        f"UPS {e['UPS']:,} · miRNA {e['miRNA']:,}"})
                lines.append(f"- Host genes ({e['name']}): NLR {e['NLR']:,}, sRNA {e['sRNA']:,}, "
                             f"UPS {e['UPS']:,}, miRNA {e['miRNA']:,}")
                add_link('Host genes', '宿主基因', '/genes/')
                break

    if not lines:
        return None
    head = ("\n\n[Cross-module records — authoritative; if a module says 'no record', "
            "answer exactly that and give its page. Copy counts exactly; never recompute or invent counts]:\n") if not zh else (
        "\n\n【跨模块记录——以下为库内真实结果；标注 no record 的模块请如实说未收录并给出页面，禁止编造数字】:\n")
    blocks = []
    if fields:
        blocks.append({'type': 'fields', 'title': '跨模块记录' if zh else 'Cross-module',
                       'subtitle': sp or '', 'fields': fields})
    if links:
        blocks.append({'type': 'links', 'title': '模块页面' if zh else 'Module pages',
                       'items': links})
    return {'text': head + '\n'.join(lines) + '\n', 'blocks': blocks}


# Primer design service (optional, falls back gracefully)
try:
    from primer_design_service import DesignJobManager
    DESIGN_SERVICE_AVAILABLE = True
except ImportError:
    DESIGN_SERVICE_AVAILABLE = False


# ======================================================================
# HTML 模板 (内嵌, 无需外部模板文件)
# ======================================================================

BASE_TEMPLATE = '''<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{% block title %}Plant Virus Primer Database{% endblock %}</title>
    <meta name="description" content="{{ meta_description|default('Plant virus primer database: 83,830 unique PCR/qPCR primer pairs across 4,789 virus species, with Primer3/varVAMP/Olivar design and a REST API.', true) }}">
    {% if canonical_url %}<link rel="canonical" href="{{ canonical_url }}">{% endif %}
    <link id="pvdb-tokens" href="/lib/design-tokens.css" rel="stylesheet">
    <link href="/lib/bootstrap.min.css" rel="stylesheet">
    <link href="/lib/bootstrap-icons.css" rel="stylesheet">
    <style>
        .navbar-nav .nav-link { white-space: nowrap; }
        .navbar { flex-wrap: nowrap; }
        /* PlantVirusDB 统一视觉：与主站 src/web/site/index.html + design-tokens.css 对齐 */
        :root {
            --bs-primary: #1a5276; --bs-primary-rgb: 26, 82, 118;
            --bs-link-color: #1f6fa9; --bs-link-color-rgb: 31, 111, 169;
            --bs-link-hover-color: #1a5276; --bs-link-hover-color-rgb: 26, 82, 118;
            --bs-body-bg: #f4f6f8; --bs-body-color: #2c3e50;
            --bs-border-color: #e2eaf1;
        }
        body { background: var(--c-bg, #f4f6f8); color: var(--c-text, #2c3e50);
               font-family: var(--font-sans, -apple-system, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif);
               font-size: 14px; }
        h1, h2, h3, h4, h5, h6 { color: var(--c-ink, #16283a); }
        h1 { font-size: clamp(22px, 2.4vw, 30px); font-weight: 650; }
        h2 { font-size: clamp(19px, 1.7vw, 23px); font-weight: 650; }
        a { color: var(--c-primary-2, #1f6fa9); }
        a:hover { color: var(--c-primary, #1a5276); }
        .container { max-width: 1440px; }
        .text-muted { color: var(--c-muted, #5f7080) !important; }

        /* 首屏：主站蓝绿渐变 hero（原 bg-success 绿块改为 pvdb-hero） */
        .pvdb-hero { background: linear-gradient(135deg, #134e6f 0%, #1a5276 45%, #1f6fa9 100%);
                     color: #fff; border-radius: 14px; padding: 28px 30px; margin-top: 18px;
                     box-shadow: 0 8px 24px rgba(16, 40, 60, .14); }
        .pvdb-hero h1 { color: #fff; margin-bottom: 8px; }
        .pvdb-hero .lead { color: rgba(255,255,255,.88); font-size: 14.5px; }
        .pvdb-hero .form-control { border: 0; border-radius: 10px; padding: 11px 14px;
                                   box-shadow: 0 4px 16px rgba(0,0,0,.18); }
        .pvdb-hero .btn-light { background: #fff; border: 0; color: #14507a;
                                font-weight: 600; border-radius: 10px; }
        .pvdb-hero .btn-light:hover { background: #eaf4fb; color: #14507a; }
        .pvdb-filter { background: #fff; border: 1px solid var(--c-line, #e2eaf1);
                       border-radius: 12px; box-shadow: 0 1px 3px rgba(16,40,60,.05); }

        /* 卡片 / 统计卡 */
        .card { background: #fff; border: 1px solid var(--c-line, #e2eaf1);
                border-radius: 12px; box-shadow: 0 1px 3px rgba(16,40,60,.06); }
        .card-header { background: #f8fbfd; border-bottom: 1px solid var(--c-line, #e2eaf1);
                       font-weight: 600; color: var(--c-ink, #16283a); }
        .card-stat { text-align: center; padding: 20px; }
        .card-stat .number { font-size: 2.2em; font-weight: 650; line-height: 1.15; }

        /* 按钮：主蓝 + 青绿辅助，替换 Bootstrap 默认高饱和色 */
        .btn { border-radius: 9px; font-weight: 500; }
        .btn-primary { background: #1a5276; border-color: #1a5276; }
        .btn-primary:hover, .btn-primary:focus { background: #1f6fa9; border-color: #1f6fa9; }
        .btn-success { background: #0f766e; border-color: #0f766e; }
        .btn-success:hover, .btn-success:focus { background: #0d625c; border-color: #0d625c; }
        .btn-info { background: #0e7490; border-color: #0e7490; color: #fff; }
        .btn-info:hover, .btn-info:focus { background: #0b5f77; border-color: #0b5f77; color: #fff; }
        .btn-outline-primary { color: #1a5276; border-color: #a9c9de; }
        .btn-outline-primary:hover { background: #eef5fa; color: #1a5276; border-color: #1f6fa9; }
        .btn-outline-secondary { color: #4a5b6b; border-color: #cfdbe5; }
        .btn-outline-secondary:hover { background: #f1f5f9; color: #243b53; }
        .btn-outline-dark { color: #243b53; border-color: #b9c8d4; }
        .btn-outline-dark:hover { background: #eef5fa; color: #1a5276; border-color: #1f6fa9; }
        .btn-outline-info, .btn-outline-success { color: #0f766e; border-color: #9fd3cb; }
        .btn-outline-info:hover, .btn-outline-success:hover { background: #ecf8f5; color: #0f5e57; }
        .btn-outline-warning { color: #b45309; border-color: #e7c79a; }
        .btn-outline-warning:hover { background: #fdf3e7; color: #b45309; }

        /* 表单 */
        .form-control, .form-select { border-color: #d7e2ea; border-radius: 9px; }
        .form-control:focus, .form-select:focus { border-color: #8ab8d6;
            box-shadow: 0 0 0 .2rem rgba(31,111,169,.15); }
        .form-control-lg { border-radius: 10px; }

        /* 表格 */
        .table { --bs-table-color: #2c3e50; }
        .table > thead.table-dark th { background: #1a5276 !important; color: #fff !important;
                                       border-color: #1a5276; }
        .table-hover > tbody > tr:hover > * { background: #f2f7fb; }
        .table > :not(caption) > * > * { border-bottom-color: #edf2f6; }

        /* 徽章 / 提示：收敛 Bootstrap 的高饱和状态色 */
        .badge { border-radius: 999px; font-weight: 600; }
        .bg-info { background: #1971c2 !important; }
        .bg-success { background: #0f766e !important; }
        .bg-warning { background: #b45309 !important; color: #fff !important; }
        .text-primary { color: #1a5276 !important; }
        .text-success { color: #0f766e !important; }
        .text-info { color: #0e7490 !important; }
        .text-warning { color: #b45309 !important; }
        .text-danger { color: #b0413e !important; }
        .alert { border-radius: 10px; border-width: 1px; }
        .alert-info { background: #eef5fa; border-color: #d3e5f1; color: #1a5276; }
        .alert-success { background: #ecf8f5; border-color: #c9e8e1; color: #0f5e57; }
        .alert-warning { background: #fdf6e7; border-color: #f0dcb4; color: #8a4b08; }
        .alert-danger { background: #fbeceb; border-color: #f0cfcc; color: #8f2f2c; }

        /* 序列块 */
        .primer-seq { font-family: var(--font-mono, Consolas, monospace); font-size: 14px;
                      background: #eef5fa; color: #123; border: 1px solid #dbe9f3;
                      padding: 4px 8px; border-radius: 6px; word-break: break-all; }
        .probe-seq { font-family: var(--font-mono, Consolas, monospace); font-size: 13px;
                     background: #e9f7f4; border: 1px solid #c9e8e1;
                     padding: 3px 6px; border-radius: 6px; }
        .score-badge { font-weight: bold; }
        .recommended { color: #0f766e; }
        .usable { color: #b45309; }
        .caution { color: #c2410c; }
        .not-recommended { color: #b0413e; }
        .search-highlight { background-color: #fff3cd; }
        .table-primer td { vertical-align: middle; }
        .copy-btn { cursor: pointer; font-size: 12px; }

        /* 移动端：site-nav 的搜索胶囊与常驻图标总宽超出 390px，隐藏搜索胶囊 */
        @media (max-width: 860px) {
            #pvdb-nav .pvdb-search { display: none !important; }
        }
    </style>
</head>
<body>
<script src="/lib/site-nav.js?v=14"></script>
    

    <div class="container">
        {% block content %}{% endblock %}
    </div>

    <script src="/lib/bootstrap.bundle.min.js"></script>
    <script>
        function copyToClipboard(text) {
            navigator.clipboard.writeText(text).then(function() {
                alert('Copied!');
            });
        }
    </script>
    {% block scripts %}{% endblock %}
    <!-- AI Chat -->
    <script src="/lib/ai-assistant.js?v=11" data-context="primers" defer></script>
</body>
</html>
'''


INDEX_TEMPLATE = BASE_TEMPLATE.replace('{% block content %}{% endblock %}', '''{% block content %}
<style>
#pvdb-help-btn { display: none !important; }
@media (min-width: 1600px) { .container { max-width: 1560px; } }
</style>
<div class="row mt-4">
    <div class="col-12">
        <div class="pvdb-hero mb-4">
            <h1><i class="bi-virus2"></i> Plant Virus Primer Database</h1>
            <p class="lead">
                {{ primer_count }} PCR/qPCR primer pairs designed for {{ species_count }} plant virus species,
                Covering major plant virus families; supports conserved-region detection, degenerate primers, and tiled amplicon design.
            </p>
            <form action="search" method="GET" class="row g-2">
                <div class="col-md-8">
                    <input type="text" name="q" class="form-control form-control-lg"
                           placeholder="Search by virus name... (e.g. Tobacco Mosaic Virus, Potyvirus)">
                </div>
                <div class="col-md-4">
                    <button type="submit" class="btn btn-light btn-lg w-100">
                        <i class="bi-search"></i> Search Primers
                    </button>
                </div>
            </form>
        </div>
    </div>
</div>

<div class="row g-4 mb-3">
    <div class="col-md-3"><div class="card card-stat bg-white">
            <div class="number text-warning">{{ families_count }}</div>
            <div class="text-muted">Virus Families</div>
        </div>
    </div>
    <div class="col-md-3"><div class="card card-stat bg-white">
            <div class="number text-primary">{{ ncbi_species_count or species_count }}</div>
            <div class="text-muted">Virus Names (NCBI)</div>
            <div class="small text-muted">{{ species_count }} ICTV species</div>
        </div>
    </div>
    <div class="col-md-3"><div class="card card-stat bg-white">
            <div class="number text-success">{{ primer_count }}</div>
            <div class="text-muted">Primer Pairs</div>
            <div class="small text-muted">PCR/qPCR</div>
        </div>
    </div>
    <div class="col-md-3"><div class="card card-stat bg-white">
            <div class="number text-info">{{ recommended_count }}</div>
            <div class="text-muted">Recommended Primers</div>
        </div>
    </div>
</div>

<div class="row mt-3">
    <div class="col-md-8">
        <div class="card mb-4">
            <div class="card-header fw-bold"><i class="bi-lightning"></i> Quick Access</div>
            <div class="card-body">
                <div class="row">
                <div class="col-md-3"><h6>By Primer Type</h6>
                    <a href="search?type=PCR" class="btn btn-outline-primary btn-sm d-block mb-1">PCR Detection</a>
                    <a href="search?type=qPCR" class="btn btn-outline-info btn-sm d-block mb-1">qPCR Real-time</a>
                    <a href="search?type=DEGENERATE" class="btn btn-outline-warning btn-sm d-block mb-1">Degenerate Primers</a>
                    <a href="search?type=TILED" class="btn btn-outline-secondary btn-sm d-block mb-1">Tiled Amplicons</a>
                    <a href="search?type=LAMP" class="btn btn-outline-success btn-sm d-block">LAMP Six-Primer Sets</a></div>
                <div class="col-md-3"><h6>Design &amp; Tools</h6>
                    <a href="design" class="btn btn-outline-dark btn-sm d-block mb-1">在线设计 PCR / qPCR / LAMP</a>
                    <a href="consensus" class="btn btn-outline-success btn-sm d-block mb-1">Consensus 引物（VHIRPrimerLab）</a>
                    <a href="lamp" class="btn btn-outline-success btn-sm d-block mb-1">LAMP 设计卡</a>
                    <a href="browse" class="btn btn-outline-secondary btn-sm d-block mb-1">按物种浏览</a>
                    <a href="api/" class="btn btn-outline-dark btn-sm d-block">REST API 文档</a></div>
                <div class="col-md-3"><h6>By Score</h6>
                    <a href="search?recommendation=RECOMMENDED" class="btn btn-outline-success btn-sm d-block mb-1">RECOMMENDED (≥80)</a>
                    <a href="search?recommendation=USABLE" class="btn btn-outline-warning btn-sm d-block mb-1">USABLE (60–79)</a>
                    <a href="search?recommendation=NOT_RECOMMENDED" class="btn btn-outline-secondary btn-sm d-block">NOT_RECOMMENDED</a></div>
                <div class="col-md-3"><h6>Data Download</h6>
                    <a href="download" class="btn btn-outline-dark btn-sm d-block mb-1">Download Page</a>
                    <a href="api/all_primers?format=csv" class="btn btn-outline-dark btn-sm d-block mb-1">Export All CSV</a>
                    <a href="api/all_primers?type=LAMP&amp;format=csv" class="btn btn-outline-success btn-sm d-block mb-1">LAMP CSV</a>
                    <a href="api/all_primers?type=LAMP&amp;format=fasta" class="btn btn-outline-success btn-sm d-block">LAMP FASTA</a></div>
                </div>
            </div>
        </div>
    </div>
    <div class="col-md-4">
        <div class="card mb-4">
            <div class="card-header fw-bold d-flex justify-content-between align-items-center flex-wrap gap-1">
                <span><i class="bi-bar-chart"></i> Primer Type Distribution</span>
                <div class="btn-group btn-group-sm" role="group" aria-label="Distribution view">
                    <button type="button" id="dist-btn-pairs" class="btn btn-sm btn-primary"
                            onclick="switchDistView('pairs')">Primer Pairs</button>
                    <button type="button" id="dist-btn-species" class="btn btn-sm btn-outline-primary"
                            onclick="switchDistView('species')">Species</button>
                </div>
            </div>
            <div class="card-body">
                {# type_counts / type_species_counts 均由后端 SQL 预聚合传入，避免每次渲染遍历 8 万行 #}
                {% set type_counts = type_counts|default({'PCR':0,'qPCR':0,'DEGENERATE':0,'TILED':0,'LAMP':0}) %}
                {% set type_species_counts = type_species_counts|default({'PCR':0,'qPCR':0,'DEGENERATE':0,'TILED':0,'LAMP':0}) %}
                {% set max_count = [type_counts.values()|max, 1]|max %}
                {% set max_species = [type_species_counts.values()|max, 1]|max %}
                {% macro dist_rows(counts, max_val) %}
                {% for t in ['PCR','qPCR','DEGENERATE','TILED','LAMP'] %}
                {% set c = counts.get(t,0) %}
                <div style="display:flex;align-items:center;margin:6px 0">
                  <span style="width:85px;font-size:11px">{{t}}</span>
                  <div style="flex:1;height:18px;background:#e9ecef;border-radius:3px;overflow:hidden">
                    <div style="height:100%;width:{{ (c/max_val*100)|int }}%;min-width:{{ '0' if c==0 else '8' }}px;background:{{ '#2b8a3e' if t=='PCR' else '#1971c2' if t=='qPCR' else '#e8590c' if t=='DEGENERATE' else '#6741d9' if t=='TILED' else '#0b7285' }};border-radius:3px;display:flex;align-items:center;padding-left:4px;font-size:10px;color:white">{{c if c>0 else ''}}</div>
                  </div>
                  <span style="width:35px;text-align:right;font-size:11px;margin-left:4px">{{c}}</span>
                </div>
                {% endfor %}
                {% endmacro %}
                <div id="dist-view-pairs">{{ dist_rows(type_counts, max_count) }}</div>
                <div id="dist-view-species" style="display:none">{{ dist_rows(type_species_counts, max_species) }}</div>
            </div>
        </div>
        <script>
        function switchDistView(mode){
            var isPairs = (mode === 'pairs');
            document.getElementById('dist-view-pairs').style.display = isPairs ? '' : 'none';
            document.getElementById('dist-view-species').style.display = isPairs ? 'none' : '';
            document.getElementById('dist-btn-pairs').className =
                'btn btn-sm ' + (isPairs ? 'btn-primary' : 'btn-outline-primary');
            document.getElementById('dist-btn-species').className =
                'btn btn-sm ' + (isPairs ? 'btn-outline-primary' : 'btn-primary');
        }
        </script>
    </div>
</div>

<div class="row g-4 mb-4">
  <div class="col-md-4">
    <div class="card h-100">
      <div class="card-header fw-bold"><i class="bi-diagram-2"></i> Top Virus Families</div>
      <div class="card-body">
        {% set max_f = [max_family|default(1), 1]|max %}
        {% for f in top_families|default([]) %}
        <div style="display:flex;align-items:center;margin:5px 0;font-size:12px">
          <a href="search?family={{ f.family|urlencode }}"
             style="width:135px;overflow:hidden;text-overflow:ellipsis;
                    white-space:nowrap;text-decoration:none"
             title="{{ f.family }}">{{ f.family }}</a>
          <div style="flex:1;height:14px;background:#e9ecef;border-radius:3px;overflow:hidden">
            <div style="height:100%;width:{{ (f.n / max_f * 100)|int }}%;
                        background:#2b8a3e;border-radius:3px"></div>
          </div>
          <span style="width:38px;text-align:right;color:#495057">{{ f.n }}</span>
        </div>
        {% endfor %}
        <div class="text-muted mt-2" style="font-size:11px">
          按物种数排序；点击科名查看该科引物。
        </div>
      </div>
    </div>
  </div>
  <div class="col-md-4">
    <div class="card h-100">
      <div class="card-header fw-bold"><i class="bi-code-slash"></i> API Quick Start</div>
      <div class="card-body" style="font-size:12px">
        <div class="mb-2 text-muted">JSON / FASTA / CSV，无需登录：</div>
        <div class="mb-1"><code>GET /api/search?q=Tobamovirus</code></div>
        <div class="mb-1"><code>GET /api/species/&lt;name&gt;</code></div>
        <div class="mb-1"><code>GET /api/lamp?species=&lt;name&gt;</code></div>
        <div class="mb-2"><code>GET /api/all_primers?type=LAMP&amp;format=csv</code></div>
        <a href="api/" class="btn btn-sm btn-outline-dark">API 文档 →</a>
      </div>
    </div>
  </div>
  <div class="col-md-4">
    <div class="card h-100">
      <div class="card-header fw-bold"><i class="bi-info-circle"></i> Database Notes</div>
      <div class="card-body" style="font-size:12px">
        <div class="d-flex justify-content-between"><span>PCR/qPCR pairs</span><b>{{ primer_count }}</b></div>
        <div class="d-flex justify-content-between"><span>LAMP sets</span><b>{{ lamp_count }}</b></div>
        <div class="d-flex justify-content-between"><span>LAMP ICTV species</span><b>{{ lamp_species }}</b></div>
        <div class="d-flex justify-content-between"><span>NCBI names</span><b>{{ ncbi_species_count }}</b></div>
        <div class="d-flex justify-content-between"><span>Virus families</span><b>{{ families_count }}</b></div>
        <hr class="my-2">
        <p class="text-muted mb-0">
          LAMP B3/LF 方向已修正；推荐级别为计算排序，订购前须按 L1-L5 实验验证。
        </p>
      </div>
    </div>
  </div>
</div>

<div class="card mb-4 mt-3">
    <div class="card-header fw-bold"><i class="bi-trophy"></i> Top 5 Species by Type &amp; Score</div>
    <div class="card-body">
        <div class="row">
        {% set type_names = {'PCR':'PCR Detection','qPCR':'qPCR Real-time','DEGENERATE':'Degenerate Primers','TILED':'Tiled Amplicons','LAMP':'LAMP Six-Primer Sets'} %}
        {% set type_colors = {'PCR':'#2b8a3e','qPCR':'#1971c2','DEGENERATE':'#e8590c','TILED':'#6741d9','LAMP':'#0b7285'} %}
        {% for t in ['PCR','qPCR','DEGENERATE','TILED','LAMP'] %}
        <div class="col mb-3">
            <div style="border-left:3px solid {{type_colors[t]}};padding-left:8px">
                <h6 style="color:{{type_colors[t]}}">{{type_names[t]}}</h6>
                {% for row in top_by_type.get(t,[]) %}
                <div style="font-size:12px;margin:3px 0;display:flex;justify-content:space-between">
                    <a href="species/{{row.species_name|urlencode}}" style="max-width:140px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;display:inline-block" title="{{row.species_name}}">{{row.species_name}}</a>
                    <span style="min-width:55px;text-align:right"><span style="font-weight:600;color:{{'#2b8a3e' if row.avg_score >= 80 else '#e8590c'}}">{{'%.0f'|format(row.avg_score)}}</span> <small class="text-muted">{{row.cnt}}</small></span>
                </div>
                {% endfor %}
            </div>
        </div>
        {% endfor %}
        </div>
    </div>
</div>
{% endblock %}''')


SEARCH_TEMPLATE = BASE_TEMPLATE.replace('{% block content %}{% endblock %}', '''{% block content %}
<div class="pvdb-hero mb-4">
    <p class="mb-1" style="font-size:11px;letter-spacing:.18em;text-transform:uppercase;color:rgba(255,255,255,.72)">
        PlantVirusDB · Primer Search
    </p>
    <h1 class="mb-2"><i class="bi-search"></i> Search Primers</h1>
    <p class="lead mb-0">
        Search primer pairs by virus name, primer type, design tool, or recommendation.
    </p>
</div>

<form action="/search" method="GET" class="row g-3 mb-4 pvdb-filter p-3">
    <div class="col-md-4">
        <label class="form-label">Virus Name / Species</label>
        <input type="text" name="q" class="form-control" value="{{ query or '' }}"
               placeholder="Enter species, genus, or family name">
    </div>
    <div class="col-md-2">
        <label class="form-label">Primer Type</label>
        <select name="type" id="typeSelect" onchange="filterMethods()" class="form-select">
            <option value="">All</option>
            {% for t in ['PCR', 'qPCR', 'DEGENERATE', 'TILED', 'LAMP'] %}
            <option value="{{ t }}" {% if type_filter == t %}selected{% endif %}>{{ t }}</option>
            {% endfor %}
        </select>
    </div>
    <div class="col-md-2">
        <label class="form-label">Design Tool</label>
        <select name="method" id="methodSelect" class="form-select">
            <option value="">All</option>
            {% for m in ['Primer3','Simple_Thermo','Primer3_qPCR','IUPAC_Degenerate','varVAMP','Olivar','varVAMP_tiled','PrimerForge'] %}
            <option value="{{ m }}" {% if method_filter == m %}selected{% endif %}>{{ m }}</option>
            {% endfor %}
        </select>
    </div>
    <div class="col-md-2">
        <label class="form-label">Recommendation</label>
        <select name="recommendation" class="form-select">
            <option value="">All</option>
            {% for r in ['RECOMMENDED', 'USABLE', 'CAUTION', 'NOT_RECOMMENDED'] %}
            <option value="{{ r }}" {% if rec_filter == r %}selected{% endif %}>{{ r }}</option>
            {% endfor %}
        </select>
    </div>
    <div class="col-md-2 d-flex align-items-end">
        <button type="submit" class="btn btn-primary w-100">
            <i class="bi-search"></i> Search
        </button>
    </div>
</form>

{% if results %}
<div class="alert alert-info">
    <strong>{{ total }}</strong> primer pairs found (showing first {{ results|length }})
</div>

<div class="table-responsive">
<table class="table table-hover table-primer">
    <thead class="table-dark">
        <tr>
            <th>Species</th>
            <th>Type</th>
            <th>Forward (5'→3')</th>
            <th>Reverse (5'→3')</th>
            <th>Product</th>
            <th>Score</th>
            <th>Actions</th>
        </tr>
    </thead>
    <tbody>
    {% for r in results %}
    <tr>
        <td>
            <a href="/species/{{ r.species_name | urlencode }}">{{ r.species_name[:30] }}</a>
            {% if r.genus %}<br><small class="text-muted">{{ r.genus }}</small>{% endif %}
        </td>
        <td><span class="badge bg-{{ 'primary' if r.primer_type=='PCR' else 'info' if r.primer_type=='qPCR' else 'warning' }}">{{ r.primer_type }}</span></td>
        <td><span class="primer-seq">{{ r.fwd_sequence }}</span>
            <button class="copy-btn btn btn-sm btn-outline-secondary" onclick="copyToClipboard('{{ r.fwd_sequence }}')" title="Copy">📋</button>
        </td>
        <td><span class="primer-seq">{{ r.rev_sequence }}</span>
            <button class="copy-btn btn btn-sm btn-outline-secondary" onclick="copyToClipboard('{{ r.rev_sequence }}')" title="Copy">📋</button>
        </td>
        <td>{{ r.product_size }}bp</td>
        <td>
            <span class="score-badge {{ 'recommended' if r.recommendation in ('RECOMMENDED','PASS') else 'usable' if r.recommendation=='USABLE' else 'not-recommended' }}">
                {{ "%.0f"|format(r.overall_score or 0) }}
            </span>
        </td>
        <td>
            <a href="/primer/{{ r.primer_id }}" class="btn btn-sm btn-outline-primary">Details</a>
            <a href="/api/primer/{{ r.primer_id }}?format=fasta" class="btn btn-sm btn-outline-success">FASTA</a>
        </td>
    </tr>
    {% endfor %}
    </tbody>
</table>
</div>
{% elif query or type_filter %}
<div class="alert alert-warning">No matching primers found.</div>
{% endif %}
<script>
var methodGroups = {Primer3:'PCR',Simple_Thermo:'PCR',Primer3_qPCR:'qPCR',IUPAC_Degenerate:'DEGENERATE',varVAMP:'DEGENERATE',Olivar:'TILED',varVAMP_tiled:'TILED',PrimerForge:'TILED'};
(function(){
  var opts = document.getElementById('methodSelect').options;
  for (var i = 0; i < opts.length; i++) {
    if (opts[i].value) opts[i].setAttribute('data-type', methodGroups[opts[i].value] || '');
  }
  // Filter by current type on page load, preserving existing method selection
  filterMethods(false);
})();
function filterMethods(resetVal) {
  var t = document.getElementById('typeSelect').value;
  var sel = document.getElementById('methodSelect');
  if (resetVal !== false) sel.value = '';  // Reset only when user switches type
  for (var i = 0; i < sel.options.length; i++) {
    var ok = !t || sel.options[i].getAttribute('data-type') === t || !sel.options[i].value;
    sel.options[i].disabled = !ok;
  }
}
</script>
{% endblock %}''')


LAMP_TEMPLATE = BASE_TEMPLATE.replace('{% block content %}{% endblock %}', '''{% block content %}
<div class="row mt-4">
  <div class="col-12">
    <div class="pvdb-hero mb-4">
      <h1><i class="bi-thermometer-half"></i> LAMP 六引物组</h1>
      <p class="lead mb-2">
        {{ n_sets }} 套六引物组 / {{ n_species }} 个 ICTV 种；
        {% if n_ncbi %}NCBI 名 {{ n_ncbi }} 个（同义名自动解析到规范名）；{% endif %}
        其中 {{ n_with_lf }} 套带 LF/LB 环引物。
        设计目标为保守区，坐标为共识序列 1 基起点。
      </p>
      <form action="lamp" method="GET" class="row g-2">
        <div class="col-md-8">
          <input type="text" name="q" value="{{ q or '' }}"
                 class="form-control form-control-lg"
                 placeholder="按病毒物种名搜索，如 Tobamovirus tabaci">
        </div>
        <div class="col-md-4">
          <button class="btn btn-light btn-lg w-100" type="submit">
            <i class="bi-search"></i> 搜索 LAMP
          </button>
        </div>
      </form>
    </div>
  </div>
</div>

{% if sets %}
<style>
.lamp-chip{display:inline-flex;flex-direction:column;align-items:flex-start;
  padding:4px 8px;border-radius:6px;margin:0 5px 5px 0;font-size:11.5px;
  line-height:1.3;min-width:70px}
.lamp-chip b{font-size:12px}
.lamp-chip .m{color:#495057;font-size:10.5px}
.lamp-fip{background:#fff9db;border:1px solid #ffe066;border-radius:6px;
  padding:6px 8px;font-size:12px}
.lamp-bip{background:#e7f5ff;border:1px solid #a5d8ff;border-radius:6px;
  padding:6px 8px;font-size:12px}
</style>
<div class="d-flex justify-content-between align-items-center mt-3 mb-2">
  <h5 class="mb-0">
    {% if selected_species %}{{ selected_species }}{% else %}Top LAMP sets{% endif %}
    <span class="text-muted" style="font-size:13px">（{{ sets|length }} 套）</span>
  </h5>
  <a class="btn btn-sm btn-outline-dark"
     href="../api/all_primers?type=LAMP&format=csv{% if selected_species %}&species={{ selected_species|urlencode }}{% endif %}">
     ⬇ Export CSV</a>
</div>
{% if not selected_species %}
<div class="text-muted mb-2" style="font-size:12px">
  当前显示全库最高分 20 套；在上方搜索物种可查看该物种全部套。
</div>
{% endif %}
<div class="row g-3 mb-4">
  {% for s in sets %}
  <div class="col-md-6">
    <div class="card h-100" style="border-radius:12px">
      <div class="card-body">
        <div class="d-flex align-items-start gap-3">
          <div style="width:44px;height:44px;border-radius:10px;background:#0b7285;
                      color:#fff;font-weight:700;display:flex;align-items:center;
                      justify-content:center;font-size:18px;flex:none">{{ s.rank }}</div>
          <div style="flex:1;min-width:0">
            <div style="font-size:15px">
              <b>Score {{ "%.2f"|format(s.score10) }}</b>
              <span class="text-muted">penalty {{ "%.2f"|format(s.penalty) }}</span>
              {% if s.warn_count %}<span class="text-danger">⚠ {{ s.warn_count }}</span>{% endif %}
            </div>
            <div class="text-muted" style="font-size:12px;white-space:nowrap;
                 overflow:hidden;text-overflow:ellipsis">
              {{ s.species_name }}{% if s.segment %} · {{ s.segment }}{% endif %}
              · {{ s.product_bp or 0 }} bp · {{ s.n_isolates or 0 }} isolates
            </div>
          </div>
        </div>
        <div class="mt-2">
          {% for c in s.chips %}
          <span class="lamp-chip" style="background:{{ c.bg }};border:1px solid {{ c.bd }}">
            <b>{{ c.label }}</b>
            <span class="m">{{ c.len }}nt · {{ "%.1f"|format(c.tm) }}°C</span>
          </span>
          {% endfor %}
        </div>
        <div class="row g-2 mt-1">
          <div class="col-6"><div class="lamp-fip">FIP
            <code>{{ s.fip_short }}</code></div></div>
          <div class="col-6"><div class="lamp-bip">BIP
            <code>{{ s.bip_short }}</code></div></div>
        </div>
        <div class="text-end mt-1">
          <a href="lamp/{{ s.lamp_id }}" class="btn btn-sm btn-link">查看详情 →</a>
        </div>
      </div>
    </div>
  </div>
  {% endfor %}
</div>
{% endif %}

<div class="card mb-4">
  <div class="card-body">
    <div class="d-flex justify-content-between align-items-center mb-2">
      <h5 class="mb-0">按物种浏览（{{ species_rows|length }} 种）</h5>
      <div>
        <a class="btn btn-sm btn-outline-dark"
           href="../api/all_primers?type=LAMP&format=fasta">下载全部 LAMP FASTA</a>
        <a class="btn btn-sm btn-outline-dark"
           href="../api/all_primers?type=LAMP&format=csv">下载 CSV</a>
      </div>
    </div>
    <div class="table-responsive">
      <table class="table table-hover">
        <thead class="table-dark"><tr>
          <th>物种</th><th>片段</th><th>套数</th><th>最优评分</th>
          <th>分离株</th><th>最低覆盖</th><th>共识长</th><th></th>
        </tr></thead><tbody>
        {% for r in species_rows %}
        <tr>
          <td>{{ r.species_name }}</td>
          <td>{{ r.n_seg or 1 }}</td>
          <td>{{ r.n_sets }}</td>
          <td><span class="score-badge recommended">{{ "%.1f"|format(r.best_score or 0) }}</span></td>
          <td>{{ r.n_isolates or 0 }}</td>
          <td>{{ "%.0f"|format((r.cov_min or 0)*100) }}%</td>
          <td>{{ r.consensus_len or 0 }}</td>
          <td><a href="../species/{{ r.species_name|urlencode }}#lamp"
                 class="btn btn-sm btn-outline-primary">六引物组 →</a></td>
        </tr>
        {% endfor %}
        </tbody>
      </table>
    </div>
    <p class="text-muted" style="font-size:12px;margin-bottom:0">
      证据边界：LAMP 设计为计算候选，仅做优先级排序；订购前须按 L1-L5
      自验（65°C Bst 体系、内外引物浓度比、环引物增益）。
    </p>
  </div>
</div>
{% endblock %}''')


LAMP_DETAIL_TEMPLATE = BASE_TEMPLATE.replace('{% block content %}{% endblock %}', '''{% block content %}
<style>
.lamp-chip{display:inline-flex;flex-direction:column;align-items:flex-start;
  padding:5px 9px;border-radius:6px;margin:0 6px 6px 0;font-size:12px;
  line-height:1.35;min-width:78px}
.lamp-chip b{font-size:12.5px}
.lamp-chip .m{color:#495057;font-size:11px}
.lamp-hl{border-radius:2px;padding:1px 0}
.svb{border:1px solid #eceff1;border-radius:6px;padding:8px 10px;
  margin:8px 0;background:#fff}
.svr{display:flex;align-items:baseline;margin:2px 0}
.svl{width:78px;flex:none;font-size:11.5px;color:#90a4ae;
  font-family:Consolas,monospace}
.svs{font-family:Consolas,monospace;font-size:13px;letter-spacing:0.6px;
  white-space:pre;overflow-x:auto}
.svc{display:flex;font-family:Consolas,monospace;font-size:10.5px;
  color:#b0bec5;margin-left:78px;margin-top:2px}
.svc span{width:10ch;flex:none}
</style>
<a href="../lamp{% if s.species_name %}?species={{ s.species_name|urlencode }}{% endif %}"
   class="btn btn-sm btn-outline-secondary mt-4">← 返回 LAMP 列表</a>
<h3 class="mt-3">Set #{{ s.rank }} · Score {{ "%.2f"|format(s.score10) }}
  <span class="text-muted" style="font-size:13px">penalty {{ "%.2f"|format(s.penalty) }}</span>
</h3>
<div class="text-muted" style="font-size:13px">
  {{ s.species_name }}{% if s.segment %} · {{ s.segment }}{% endif %}
  · {{ s.n_isolates or 0 }} isolates · {{ s.product_bp or 0 }} bp
  {% if s.accession %} · GenBank {{ s.accession }}{% endif %}
</div>

<div class="card mt-3"><div class="card-body">
  <div style="display:flex;gap:10px;align-items:center;margin-bottom:10px">
    <span class="badge bg-success" style="font-size:15px">{{ s.rank }}</span>
    <b>Score {{ "%.2f"|format(s.score10) }}</b>
    <span class="text-muted">penalty {{ "%.2f"|format(s.penalty) }}</span>
    {% if s.warn_count %}<span class="text-danger">⚠ {{ s.warn_count }}</span>{% endif %}
  </div>
  <div>
    {% for c in s.chips %}
    <span class="lamp-chip" style="background:{{ c.bg }};border:1px solid {{ c.bd }}">
      <b>{{ c.label }}</b>
      <span class="m">{{ c.len }}nt · {{ "%.1f"|format(c.tm) }}°C</span>
    </span>
    {% endfor %}
  </div>

  <div class="row g-2 mt-2">
    <div class="col-md-6">
      <div style="background:#fff9db;border:1px solid #ffe066;border-radius:6px;padding:10px">
        <b>FIP — F1c + F2</b>
        <div style="font-family:Consolas,monospace;font-size:13px;word-break:break-all">{{ s.fip_seq }}</div>
      </div>
    </div>
    <div class="col-md-6">
      <div style="background:#e7f5ff;border:1px solid #a5d8ff;border-radius:6px;padding:10px">
        <b>BIP — B1c + B2</b>
        <div style="font-family:Consolas,monospace;font-size:13px;word-break:break-all">{{ s.bip_seq }}</div>
      </div>
    </div>
  </div>

  <div class="table-responsive mt-3">
    <table class="table table-sm table-hover" style="font-size:12.5px">
      <thead class="table-light"><tr>
        <th>PRIMER</th><th>POSITION</th><th>LENGTH</th><th>TM (°C)</th>
        <th>GC (%)</th><th>3'DG</th><th>SEQUENCE (5'→3')</th><th>覆盖</th>
      </tr></thead><tbody>
      {% for c in s.chips %}
      <tr>
        <td><b>{{ c.label }}</b></td>
        <td>{{ c.pos }}</td><td>{{ c.len }}</td>
        <td>{{ "%.2f"|format(c.tm) }}</td><td>{{ "%.2f"|format(c.gc) }}</td>
        <td>{{ "%.2f"|format(c.dg) }}</td>
        <td style="font-family:Consolas,monospace">{{ c.seq }}</td>
        <td>{% if c.cov is not none %}{{ "%.0f"|format(c.cov*100) }}%{% else %}-{% endif %}</td>
      </tr>
      {% endfor %}
      </tbody>
    </table>
  </div>
  <div class="text-muted" style="font-size:12px">
    Feedback:
    <button class="btn btn-sm btn-outline-success" onclick="alert('已记录：Good')">Good</button>
    <button class="btn btn-sm btn-outline-danger" onclick="alert('已记录：Bad')">Bad</button>
    <span class="ms-2">证据边界：计算候选，订购前须按 L1-L5 自验。</span>
  </div>
</div></div>

{% if blocks %}
<h5 class="mt-4">Sequence View
  <span class="text-muted" style="font-size:12px">
    (pos {{ s.context_start }}–{{ s.context_start + s.context_seq|length - 1 }})
  </span>
</h5>
<div style="font-size:12px;margin:4px 0 8px">
  {% for l in legend %}
  <span style="margin-right:14px;white-space:nowrap">
    <i style="display:inline-block;width:12px;height:12px;border-radius:2px;
      background:{{ l.bg }};vertical-align:-1px;margin-right:4px"></i>
    {{ l.label }} {{ "%.1f"|format(l.tm) }}°C
  </span>
  {% endfor %}
</div>
{% for b in blocks %}
<div class="svb">
  <div class="svr"><span class="svl">5' Target</span>
    <span class="svs">{{ b.target|safe }}</span></div>
  <div class="svr"><span class="svl">5' Comp</span>
    <span class="svs">{{ b.comp|safe }}</span></div>
  <div class="svc">{{ b.coords|safe }}</div>
</div>
{% endfor %}
{% else %}
<div class="alert alert-warning mt-3">
  该套没有序列上下文（多分离物共识或登录号缺失），Sequence View 不可用。
</div>
{% endif %}
{% endblock %}''')


SPECIES_TEMPLATE = BASE_TEMPLATE.replace('{% block content %}{% endblock %}', '''{% block content %}
<h2 class="mt-4"><i class="bi-virus"></i> {{ species }}</h2>
{% if alias_of %}
<div class="alert alert-info py-2" style="font-size:13px">
  NCBI 同义名 <b>{{ species }}</b> → ICTV 规范名
  <a href="/species/{{ alias_of|urlencode }}">{{ alias_of }}</a>；以下展示规范名的引物。
</div>
{% endif %}
<p class="text-muted">
    {% if taxonomy.genus %}Genus: <strong>{{ taxonomy.genus }}</strong> |{% endif %}
    {% if taxonomy.family %}Family: <strong>{{ taxonomy.family }}</strong> |{% endif %}
    Priority: <span class="badge bg-{{ 'danger' if taxonomy.priority=='HIGH' else 'warning' if taxonomy.priority=='MEDIUM' else 'secondary' }}">{{ taxonomy.priority }}</span>
</p>

<div class="row g-3 mb-4">
    <div class="col-md-3">
        <div class="card text-center"><div class="card-body">
            <h3 class="text-primary">{{ primers|length if primers else 0 }}</h3>
            <small class="text-muted">Primer Pairs</small>
        </div></div>
    </div>
    <div class="col-md-3">
        <div class="card text-center"><div class="card-body">
            <h3 class="text-success">{{ recommended_count }}</h3>
            <small class="text-muted">Recommended</small>
        </div></div>
    </div>
    {% if est_genome_len > 0 %}
    <div class="col-md-3">
        <div class="card text-center"><div class="card-body">
            <h3 class="text-info">{{ est_genome_len }}</h3>
            <small class="text-muted">Genome Length (bp)</small>
        </div></div>
    </div>
    {% endif %}
</div>

{% if est_genome_len > 0 %}
<div class="card mb-3"><div class="card-body">
    <h5>Genome Primer Coverage Map ({{ est_genome_len }} bp)</h5>
    <div id="genome-viz-container" style="overflow-x:auto;max-width:100%">
    <div id="genome-viz-inner" style="min-width:600px">
    {% set types = ['PCR','qPCR','DEGENERATE','TILED'] %}
    {% set colors = {'PCR':'#2b8a3e','qPCR':'#1971c2','DEGENERATE':'#e8590c','TILED':'#6741d9'} %}
    {% set light_colors = {'PCR':'#d3f9d8','qPCR':'#d0ebff','DEGENERATE':'#ffe8cc','TILED':'#e8d9ff'} %}
    {% for t in types %}
    {% set t_primers = primers | selectattr('primer_type','equalto',t) | selectattr('fwd_position') | list %}
    <div class="genome-track" data-type="{{t}}" style="margin:6px 0;{% if t_primers|length == 0 %}display:none{% endif %}">
      <div style="display:flex;align-items:center">
        <span style="width:80px;font-size:12px;font-weight:700;color:{{colors[t]}};flex-shrink:0">{{t}} <span style="font-weight:400;font-size:10px;color:#868e96">{{t_primers|length}}</span></span>
        <div style="flex:1;position:relative;background:#fafafa;border-radius:4px;border:1px solid #e0e0e0;min-height:{{t_primers|length*14+4}}px">
        {% for p in t_primers %}
        {% set mc = {'Olivar':'#7b2d8e','varVAMP_tiled':'#2d8e7b','PrimerForge':'#8e7b2d'}.get(p.design_method, colors[t]) %}
        {% set mlc = {'Olivar':'#e8d9ff','varVAMP_tiled':'#d9ffe8','PrimerForge':'#ffe8d9'}.get(p.design_method, light_colors[t]) %}
        {% set raw_fp = (p.fwd_position or 0) | float %}
        {% set raw_rp = (p.rev_position or 0) | float %}
        {# Viroid circular assembly fix: wrap modulo to real genome coordinates #}
        {% set fp = raw_fp % est_genome_len if est_genome_len > 0 else raw_fp %}
        {% set rp_diff = raw_rp - raw_fp %}
        {% set rp = fp + rp_diff %}
        {% if rp > fp %}
        {% set left_pct = [fp / est_genome_len * 100, 95] | min %}
        {% set width_pct = [rp_diff / est_genome_len * 100, 100 - left_pct] | min %}
        {% set primer_w = (p.fwd_sequence|length or 21) / est_genome_len * 100 %}
        {% set rev_w = (p.rev_sequence|length or 21) / est_genome_len * 100 %}
        {% set top_y = loop.index0 * 14 + 2 %}
        <a href="/primer/{{p.primer_id}}" style="text-decoration:none" title="Pair {{p.pair_id}} | {{t}} | {{fp|int}}-{{rp|int}} ({{(rp-fp)|int}}bp) | Score: {{'%.0f'|format(p.overall_score or 0)}}{% if p._hit %} | {{p._hit}}{% endif %}">
        <div style="position:absolute;left:{{'%.2f'|format(left_pct)}}%;top:{{top_y+4}}px;width:{{'%.2f'|format(width_pct)}}%;height:3px;background:{{mlc}};border-radius:1px;cursor:pointer"></div>
        <div style="position:absolute;left:{{'%.2f'|format(left_pct)}}%;top:{{top_y}}px;width:{{'%.2f'|format(primer_w)}}%;height:10px;background:{{mc}};border-radius:3px;cursor:pointer;opacity:0.8"></div>
        <div style="position:absolute;left:{{'%.2f'|format(left_pct+width_pct-rev_w)}}%;top:{{top_y}}px;width:{{'%.2f'|format(rev_w)}}%;height:10px;background:{{mc}};border-radius:3px;cursor:pointer;opacity:0.5"></div>
        </a>
        {% elif (p.product_size or 0) > 0 or p.primer_type == 'TILED' %}
        {% set tile_id = (p.tile_id or 1) | int %}
        {% set left_pct = [(tile_id * 5) % 90, 90] | min %}
        {% set width_pct = [[(p.product_size or 200) / est_genome_len * 100, 20]|min, 100 - left_pct] | min %}
        {% set top_y = loop.index0 * 14 + 2 %}
        <a href="/primer/{{p.primer_id}}" style="text-decoration:none" title="Pair {{p.pair_id}} | {{t}} | {{(p.product_size or 0)|int}}bp | Score: {{'%.0f'|format(p.overall_score or 0)}}">
        <div style="position:absolute;left:{{'%.2f'|format(left_pct)}}%;top:{{top_y+4}}px;width:{{'%.2f'|format(width_pct)}}%;height:3px;background:{{mlc}};border-radius:1px;cursor:pointer"></div>
        <div style="position:absolute;left:{{'%.2f'|format(left_pct)}}%;top:{{top_y}}px;width:{{'%.2f'|format(primer_w)}}%;height:10px;background:{{mc}};border-radius:3px;cursor:pointer;opacity:0.8"></div>
        <div style="position:absolute;left:{{'%.2f'|format(left_pct+width_pct-rev_w)}}%;top:{{top_y}}px;width:{{'%.2f'|format(rev_w)}}%;height:10px;background:{{mc}};border-radius:3px;cursor:pointer;opacity:0.5"></div>
        </a>
        {% endif %}
        {% endfor %}
        </div>
      </div>
    </div>
    {% endfor %}
    <div style="display:flex;margin-top:6px;padding-left:80px;font-size:10px;color:#868e96;justify-content:space-between;border-top:1px solid #eee;padding-top:4px">
      <span>1 bp</span><span>{{ (est_genome_len/2)|int }} bp</span><span>{{ est_genome_len }} bp</span>
    </div>
    {% if cds_feats %}
    <div style="display:flex;align-items:flex-start;margin-top:8px;padding-left:80px">
      <div style="flex:1;position:relative;background:#f4f9ff;border-radius:4px;border:1px solid #dbe7f3;min-height:46px">
        {% for f in cds_feats %}
        {% set fl = ((f.start - 1) / est_genome_len * 100) %}
        {% set fw = [[(f.end - f.start + 1) / est_genome_len * 100, 100 - fl] | min, 98] | min %}
        <div style="position:absolute;left:{{'%.2f'|format(fl)}}%;top:{{2 if f.strand >= 0 else 24}}px;width:{{'%.2f'|format(fw)}}%;height:18px;background:{{'#74c0fc' if f.strand >= 0 else '#b197fc'}};opacity:0.78;border-radius:3px" title="{{f.gene or (f.product or 'CDS')}} · {{f.start}}..{{f.end}}{{' (complement)' if f.strand < 0}}">
          <span style="position:absolute;left:4px;top:3px;font-size:9px;color:#1a3d5c;white-space:nowrap;overflow:hidden;max-width:97%">{{ f.gene or (f.product or 'CDS')[:16] }}</span>
        </div>
        {% endfor %}
        <span style="position:absolute;left:6px;top:3px;font-size:9px;color:#868e96">CDS +</span>
        <span style="position:absolute;left:6px;top:25px;font-size:9px;color:#868e96">CDS −</span>
      </div>
    </div>
    <div style="padding-left:80px;font-size:10px;color:#868e96;margin-top:3px">CDS track from GenBank {{ cds_acc }} — hover blocks for product &amp; coordinates; hover primer pairs for their CDS hit</div>
    {% endif %}
    </div></div>
</div></div>
{% endif %}

<div class="btn-group mb-3">
    <a href="/api/species/{{ species | urlencode }}?format=fasta" class="btn btn-success">
        <i class="bi-download"></i> Export FASTA
    </a>
    <a href="/api/species/{{ species | urlencode }}?format=csv" class="btn btn-primary">
        <i class="bi-download"></i> Export CSV
    </a>
    <a href="/identify/?tab=primer&species={{ species | urlencode }}" class="btn btn-warning" onclick="sessionStorage.setItem('designSpecies','{{ species }}'); return true;">
        <i class="bi-pencil-square"></i> Design New Primers
    </a>
</div>

{% if primers or lamp_sets %}
<style>
.tab-btn { cursor:pointer; padding:6px 16px; border:1px solid #dee2e6; background:#fff; border-radius:4px 4px 0 0; margin-right:2px; }
.tab-btn.active { background:#0d6efd; color:#fff; border-color:#0d6efd; }
.tab-panel { display:none; }
.tab-panel.active { display:block; }
</style>
<div style="margin-bottom:8px">
  <button class="tab-btn active" onclick="switchTab('all')">All ({{primers|length}})</button>
  {% set pcr_list = primers|selectattr('primer_type','equalto','PCR')|list %}
  <button class="tab-btn" onclick="switchTab('PCR')">PCR ({{pcr_list|length}})</button>
  {% set qpcr_list = primers|selectattr('primer_type','equalto','qPCR')|list %}
  <button class="tab-btn" onclick="switchTab('qPCR')">qPCR ({{qpcr_list|length}})</button>
  {% set deg_list = primers|selectattr('primer_type','equalto','DEGENERATE')|list %}
  <button class="tab-btn" onclick="switchTab('DEGENERATE')">DEGENERATE ({{deg_list|length}})</button>
  {% set tiled_list = primers|selectattr('primer_type','equalto','TILED')|list %}
  <button class="tab-btn" onclick="switchTab('TILED')">TILED ({{tiled_list|length}})</button>
  {% if lamp_sets %}
  <button class="tab-btn" onclick="switchTab('LAMP')">LAMP ({{lamp_sets|length}})</button>
  {% endif %}
</div>
{% for tab_type in ['all','PCR','qPCR','DEGENERATE','TILED'] %}
<div class="tab-panel {% if tab_type=='all' %}active{% endif %}" id="tab-{{tab_type}}">
{% if tab_type=='TILED' and tiled_list %}
{% set tiled_by_method = {} %}
{% for p in tiled_list %}
  {% set m = p.design_method or 'Unknown' %}
  {% if m not in tiled_by_method %}{% set _ = tiled_by_method.update({m: []}) %}{% endif %}
  {% set _ = tiled_by_method[m].append(p) %}
{% endfor %}
<div class="card mb-3"><div class="card-body">
  <h5><i class="bi-puzzle"></i> Tiling Schemes ({{ tiled_by_method|length }} groups)</h5>
  {% for m, plist in tiled_by_method.items() %}
  <div style="border-left:3px solid #6741d9;padding-left:10px;margin-bottom:12px">
    <strong>{{ m }}</strong>: {{ plist|length }} amplicons
    {% set bp = namespace(v=0) %}{% for p in plist %}{% set bp.v = bp.v + (p.product_size or 0) %}{% endfor %}
    | coverage {{ bp.v }} bp
    {% if est_genome_len > 0 %}| {{ "%.0f"|format(bp.v / est_genome_len * 100) }}% genome{% endif %}
    | avg {{ "%.0f"|format(bp.v / plist|length) if plist else '-' }} bp
    {% set best = plist|selectattr('overall_score')|map(attribute='overall_score')|list %}
    {% if best %}| Score {{ "%.0f"|format(best|sum / best|length) }}{% endif %}
  </div>
  {% endfor %}
</div></div>
{% endif %}
<div class="table-responsive">
<table class="table table-hover"><thead class="table-dark"><tr>
  <th onclick="sortCol(0)"># ▼</th><th onclick="sortCol(1)">Type ▼</th><th>Forward</th><th>Reverse</th>
  <th>Probe</th><th onclick="sortCol(5)">Position ▼</th><th onclick="sortColNum(6)">bp ▼</th><th onclick="sortColNum(7)">GC% ▼</th><th onclick="sortColNum(8)">Score ▼</th><th>Details</th>
</tr></thead><tbody>
{% for p in primers %}
  {% if tab_type=='all' or p.primer_type==tab_type %}
  <tr>
    <td>{{ p.pair_id }}</td>
    <td><span class="badge bg-{{ 'primary' if p.primer_type=='PCR' else 'info' if p.primer_type=='qPCR' else 'warning' if p.primer_type=='DEGENERATE' else 'secondary' }}">{{ p.primer_type }}</span></td>
    <td style="font-family:monospace;max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="{{p.fwd_sequence}}">{{ p.fwd_sequence[:30] }}{% if p.fwd_sequence|length > 30 %}...{% endif %}</td>
    <td style="font-family:monospace;max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="{{p.rev_sequence}}">{{ p.rev_sequence[:30] }}{% if p.rev_sequence|length > 30 %}...{% endif %}</td>
    <td>{% if p.probe_sequence %}<span style="color:#1971c2;font-family:monospace">{{ p.probe_sequence[:20] }}...</span>{% else %}-{% endif %}</td>
    <td>{% if (p.fwd_position or 0) > 0 %}{{p.fwd_position}}-{{p.rev_position}}{% else %}-{% endif %}</td>
    <td>{{ p.product_size }}</td>
    <td>{{ "%.0f"|format(p.gc_fwd or 0) }}/{{ "%.0f"|format(p.gc_rev or 0) }}%</td>
    <td><span class="score-badge {{ 'recommended' if p.recommendation in ('RECOMMENDED','PASS') else 'usable' if p.recommendation=='USABLE' else 'caution' if p.recommendation=='CAUTION' else 'not-recommended' }}">{{ "%.0f"|format(p.overall_score or 0) }}</span></td>
    <td><a href="/primer/{{ p.primer_id }}" class="btn btn-sm btn-outline-primary">Details</a></td>
  </tr>
  {% endif %}
{% endfor %}
</tbody></table></div></div>
{% endfor %}

{% if lamp_sets %}
<div class="tab-panel" id="tab-LAMP">
  <div class="card"><div class="card-body">
    <div class="d-flex justify-content-between align-items-center">
      <h5 class="mb-0"><i class="bi-thermometer-half"></i> LAMP 六引物组（{{ lamp_sets|length }} 套）</h5>
      <a class="btn btn-sm btn-outline-success"
         href="../lamp?species={{ (canonical_species or species)|urlencode }}">
         🧬 设计卡视图（uni-shine 风格）→</a>
    </div>
    <p class="text-muted" style="font-size:13px">
      每套含 F3/B3/FIP/BIP（必需）与 LF/LB（可选）；坐标为共识序列 1 基起点，
      <code>cov</code> 为分离株位点覆盖率（0-1，≤1 错配）。
      证据边界：计算设计仅做候选排序，订购前须按 L1-L5 自验。
    </p>
    {% for s in lamp_sets %}
    <details style="border:1px solid #e9ecef;border-radius:8px;padding:8px 12px;margin-bottom:10px">
      <summary style="cursor:pointer">
        <b>{{ s.set_id }}</b>
        <span class="badge bg-dark">LAMP</span>
        {% if s.segment %}<span class="badge bg-secondary">{{ s.segment }}</span>{% endif %}
        · score {{ "%.1f"|format(s.score or 0) }}
        · 产物 {{ s.product_bp or 0 }} bp
        · {{ s.n_isolates or 0 }} 株
        · 覆盖率 {{ "%.0f"|format((s.cov_min or 0)*100) }}%
      </summary>
      {# 引物位置轨道 + 下方 GenBank CDS 区间（2026-11-24） #}
      {% set track_len = [s.span_end or 0, cds_max or 0, 1]|max %}
      {% set role_meta = [('f3','#1565c0','F3'),('f2','#1e88e5','F2'),
                           ('f1','#64b5f6','F1c'),('b1','#e53935','B1'),
                           ('b2','#c62828','B2c'),('b3','#b71c1c','B3'),
                           ('lf','#2e7d32','LF'),('lb','#43a047','LB')] %}
      <div style="position:relative;height:40px;background:#f8f9fa;border:1px solid #e9ecef;border-radius:4px;margin:8px 0"
           title="上排：引物结合区；下排：GenBank CDS（蓝=正链，紫=负链）">
        {% for role, color, label in role_meta %}
          {% set p = s[role ~ '_pos'] or 0 %}
          {% set q = s[role ~ '_seq'] or '' %}
          {% if p and q %}
          <div style="position:absolute;left:{{ '%.3f'|format((p-1)/track_len*100) }}%;width:{{ '%.3f'|format(q|length/track_len*100) }}%;top:5px;height:10px;background:{{ color }};border-radius:2px"
               title="{{ label }} {{ p }}-{{ p + q|length - 1 }} · {{ q }}"></div>
          {% endif %}
        {% endfor %}
        {% if s.n_isolates == 1 and cds_feats %}
          {% for f in cds_feats %}
          <div style="position:absolute;left:{{ '%.3f'|format((f.start-1)/track_len*100) }}%;width:{{ '%.3f'|format((f.end-f.start+1)/track_len*100) }}%;top:22px;height:8px;background:{{ '#74c0fc' if f.strand|default(1) >= 0 else '#b197dc' }};opacity:0.85;border-radius:2px"
               title="CDS {{ f.gene or f.product or '' }} {{ f.start }}-{{ f.end }}{{ ' (complement)' if f.strand|default(1) < 0 }}"></div>
          {% endfor %}
        {% endif %}
      </div>
      {% if s.cds_hits %}
      <div class="small" style="color:#495057">重叠 CDS：
        {% for f in s.cds_hits %}{{ f.gene or f.product or 'CDS' }} ({{ f.start }}–{{ f.end }}{{ '−' if f.strand|default(1) < 0 }}){% if not loop.last %}；{% endif %}{% endfor %}
      </div>
      {% elif s.n_isolates and s.n_isolates > 1 %}
      <div class="small text-muted">多分离物共识坐标：CDS 区间仅对单分离物参考序列标注。</div>
      {% elif cds_feats %}
      <div class="small text-muted">该套引物未落在 CDS 区间（非编码区）。</div>
      {% endif %}
      <div class="table-responsive" style="margin-top:8px">
        <table class="table table-sm table-bordered" style="font-size:12.5px">
          <thead class="table-light"><tr>
            <th>角色</th><th>序列 (5'-3')</th><th>位置</th>
            <th>Tm</th><th>GC%</th><th>覆盖</th>
          </tr></thead><tbody>
          {% for role, label in [('f3','F3'),('f2','F2'),('f1','F1c'),('b1','B1'),
                                  ('b2','B2c'),('b3','B3'),('lf','LF'),('lb','LB')] %}
            {% set seq = s[role ~ '_seq'] %}
            {% if seq %}
            <tr>
              <td><b>{{ label }}</b></td>
              <td style="font-family:Consolas,monospace">{{ seq }}</td>
              <td>{{ s[role ~ '_pos'] or '-' }}</td>
              <td>{{ "%.1f"|format(s[role ~ '_tm'] or 0) }}</td>
              {% if role in ['lf','lb'] %}
              <td>-</td>
              {% else %}
              <td>{{ "%.0f"|format(s[role ~ '_gc'] or 0) }}</td>
              {% endif %}
              <td>{% if s[role ~ '_cov'] is not none %}{{ "%.0f"|format((s[role ~ '_cov'] or 0)*100) }}%{% else %}-{% endif %}</td>
            </tr>
            {% endif %}
          {% endfor %}
          <tr><td><b>FIP</b></td>
            <td style="font-family:Consolas,monospace">{{ s.fip_seq }}</td>
            <td>-</td><td>{{ "%.1f"|format(s.fip_tm or 0) }}</td><td>-</td><td>-</td></tr>
          <tr><td><b>BIP</b></td>
            <td style="font-family:Consolas,monospace">{{ s.bip_seq }}</td>
            <td>-</td><td>{{ "%.1f"|format(s.bip_tm or 0) }}</td><td>-</td><td>-</td></tr>
          </tbody>
        </table>
      </div>
    </details>
    {% endfor %}
    <a class="btn btn-sm btn-outline-dark"
       href="../api/all_primers?type=LAMP&format=fasta&species={{ species|urlencode }}">
      下载该物种 LAMP FASTA</a>
  </div></div>
</div>
{% endif %}

<script>
function switchTab(type) {
  document.querySelectorAll('.tab-btn').forEach(b=>b.classList.remove('active'));
  document.querySelectorAll('.tab-panel').forEach(p=>p.classList.remove('active'));
  document.querySelectorAll('.tab-btn').forEach(b=>{if(b.textContent.trim().startsWith(type))b.classList.add('active')});
  document.getElementById('tab-'+type).classList.add('active');
  // Toggle genome tracks to match
  document.querySelectorAll('.genome-track').forEach(track => {
    if (type === 'all') { track.style.display = ''; }
    else { track.style.display = track.dataset.type === type ? '' : 'none'; }
  });
  // Show scrollbar only for 'all' view
  var c = document.getElementById('genome-viz-container');
  if (c) { c.style.overflowX = type === 'all' ? 'auto' : 'hidden'; }
}
var sortDir = {};
function getSortTbody() {
  var panel = document.querySelector('.tab-panel.active') || document.querySelector('.tab-panel');
  return panel ? panel.querySelector('tbody') : document.querySelector('tbody');
}
function sortCol(n) {
  var t = getSortTbody(); if (!t) return;
  var rows = Array.from(t.rows);
  sortDir[n] = !sortDir[n];
  rows.sort(function(a,b) {
    var va = (a.cells[n]||{textContent:''}).textContent.trim();
    var vb = (b.cells[n]||{textContent:''}).textContent.trim();
    return sortDir[n] ? va.localeCompare(vb) : vb.localeCompare(va);
  });
  rows.forEach(function(r){ t.appendChild(r); });
}
function sortColNum(n) {
  var t = getSortTbody(); if (!t) return;
  var rows = Array.from(t.rows);
  sortDir[n] = !sortDir[n];
  rows.sort(function(a,b) {
    var va = parseFloat((a.cells[n]||{textContent:'0'}).textContent)||0;
    var vb = parseFloat((b.cells[n]||{textContent:'0'}).textContent)||0;
    return sortDir[n] ? va - vb : vb - va;
  });
  rows.forEach(function(r){ t.appendChild(r); });
}
</script>
<script>
if (location.hash === '#lamp') {
  var lb = document.getElementById('tab-LAMP');
  if (lb) { try { switchTab('LAMP'); } catch (e) {} }
}
</script>
{% else %}
<div class="alert alert-warning">No primer data for this species. Please run the primer design pipeline first.</div>
{% endif %}
{% endblock %}''')


PRIMER_DETAIL_TEMPLATE = BASE_TEMPLATE.replace('{% block content %}{% endblock %}', '''{% block content %}
<h2 class="mt-4"><i class="bi-eye"></i> Primer Details</h2>

<div class="row">
    <div class="col-md-8">
        <div class="card mb-3">
            <div class="card-header fw-bold">Basic Information</div>
            <div class="card-body">
                <table class="table table-sm">
                    <tr><td width="150"><strong>Species</strong></td><td><a href="/species/{{ p.species_name | urlencode }}">{{ p.species_name }}</a></td></tr>
                    <tr><td><strong>Primer Type</strong></td><td><span class="badge bg-primary">{{ p.primer_type }}</span></td></tr>
                    <tr><td><strong>Pair #</strong></td><td>#{{ p.pair_id }}</td></tr>
                    <tr><td><strong>Design Method</strong></td><td>{{ p.design_method or 'N/A' }}</td></tr>
                    <tr><td><strong>Genome Size</strong></td><td>{{ genome_len }} bp</td></tr>
                    {% if (p.fwd_position or 0) > 0 and (p.rev_position or 0) > (p.fwd_position or 0) %}
                    <tr><td><strong>Primer Position</strong></td><td>Fwd: {{ p.fwd_position }} &mdash; Rev: {{ p.rev_position }}</td></tr>
                    {% endif %}
                    {% if primer_cds %}
                    <tr><td><strong>CDS</strong></td><td>
                      {% for f in primer_cds %}{{ f.gene or f.product or 'CDS' }} ({{ f.start }}–{{ f.end }}{{ '−' if f.strand|default(1) < 0 }}){% if not loop.last %}；{% endif %}{% endfor %}
                      <span class="text-muted small">from GenBank {{ cds_acc }}</span>
                    </td></tr>
                    {% endif %}
                    <tr><td><strong>Product Size</strong></td><td>{{ p.product_size }} bp</td></tr>
                </table>
            </div>
        </div>

        {% if genome_len > 0 and ((p.fwd_position or 0) > 0 or (p.product_size or 0) > 0) %}
        <div class="card mb-3">
            <div class="card-header fw-bold">Genome Position</div>
            <div class="card-body">
                <div style="position:relative;height:40px;background:#f5f5f5;border-radius:4px;border:1px solid #e0e0e0">
                    {% if (p.fwd_position or 0) > 0 %}
                    {% set fp2 = (p.fwd_position or 0) | float %}
                    {% set rp2_diff = ((p.rev_position or 0) - fp2) | float %}
                    {% set left2 = [fp2 / genome_len * 100, 95] | min %}
                    {% set w2 = [rp2_diff / genome_len * 100, 100 - left2] | min %}
                    {% elif (p.product_size or 0) > 0 %}
                    {% set left2 = [20, 90] | min %}
                    {% set w2 = [[p.product_size / genome_len * 100, 30]|min, 100 - left2] | min %}
                    {% endif %}
                    <div style="position:absolute;left:{{'%.1f'|format(left2)}}%;top:8px;width:{{'%.1f'|format(w2)}}%;height:10px;background:#1971c2;border-radius:3px;opacity:0.7"></div>
                    <div style="position:absolute;left:{{'%.1f'|format(left2)}}%;top:22px;height:8px;width:2px;background:#2b8a3e" title="Fwd {{ p.fwd_position }}"></div>
                    <div style="position:absolute;left:{{'%.1f'|format(left2+w2)}}%;top:22px;height:8px;width:2px;background:#e03131" title="Rev {{ p.rev_position }}"></div>
                    <div style="position:absolute;left:0;bottom:0;font-size:9px;color:#868e96;padding:2px 4px">1 bp</div>
                    <div style="position:absolute;right:0;bottom:0;font-size:9px;color:#868e96;padding:2px 4px">{{ genome_len }} bp</div>
                </div>
                <div style="display:flex;margin-top:4px;font-size:10px;color:#868e96;gap:8px">
                    <span><span style="color:#2b8a3e">&#9632;</span> Fwd</span>
                    <span><span style="color:#1971c2">&#9632;</span> amplicons</span>
                    <span><span style="color:#e03131">&#9632;</span> Rev</span>
                </div>
            </div>
        </div>
        {% endif %}

        <div class="card mb-3">
            <div class="card-header fw-bold">Primer Sequences</div>
            <div class="card-body">
                <h6>Forward Primer (5'→3')</h6>
                <div class="primer-seq p-3 mb-3">{{ p.fwd_sequence }} <button class="copy-btn btn btn-sm btn-outline-secondary float-end" onclick="copyToClipboard('{{ p.fwd_sequence }}')">Copy</button></div>
                <div class="row">
                    <div class="col">Length: {{ p.fwd_sequence|length }}bp</div>
                    <div class="col">Tm: {{ "%.1f"|format(p.fwd_tm or 0) }}°C</div>
                    <div class="col">GC: {{ "%.1f"|format(p.gc_fwd or 0) }}%</div>
                </div>

                <hr>

                <h6>Reverse Primer (5'→3')</h6>
                <div class="primer-seq p-3 mb-3">{{ p.rev_sequence }} <button class="copy-btn btn btn-sm btn-outline-secondary float-end" onclick="copyToClipboard('{{ p.rev_sequence }}')">Copy</button></div>
                <div class="row">
                    <div class="col">Length: {{ p.rev_sequence|length }}bp</div>
                    <div class="col">Tm: {{ "%.1f"|format(p.rev_tm or 0) }}°C</div>
                    <div class="col">GC: {{ "%.1f"|format(p.gc_rev or 0) }}%</div>
                </div>

                {% if p.probe_sequence %}
                <hr>
                <h6><i class="bi bi-pin"></i> TaqMan Probe</h6>
                <div class="probe-seq p-3 mb-2">{{ p.probe_sequence }}</div>
                <small>Probe Tm: {{ "%.1f"|format(p.probe_tm or 0) }}°C</small>
                {% endif %}
            </div>
        </div>

        {% if v %}
        <div class="card mb-3">
            <div class="card-header fw-bold">Validation Results</div>
            <div class="card-body">
                <h4 class="{{ 'recommended' if v.recommendation in ('RECOMMENDED','PASS') else 'usable' if v.recommendation=='USABLE' else 'text-danger' }}">
                    {{ '%.0f'|format(v.overall_score or 0) }}  — 
                    {% if v.recommendation in ('RECOMMENDED','PASS') %}✅ RECOMMENDED
                    {% elif v.recommendation == 'USABLE' %}⚠️ USABLE
                    {% elif v.recommendation == 'CAUTION' %}⚠️ CAUTION
                    {% else %}❌ NOT RECOMMENDED{% endif %}
                </h4>

                <h6 class="mt-3">Dimer Analysis</h6>
                {% set dimer_html = _dimer_viz_html(p.fwd_sequence, 'Fwd Self-Dimer') %}
                {% if dimer_html %}<div class="mb-2">{{ dimer_html | safe }}</div>{% endif %}
                {% set dimer_html = _dimer_viz_html(p.rev_sequence, 'Rev Self-Dimer') %}
                {% if dimer_html %}<div class="mb-2">{{ dimer_html | safe }}</div>{% endif %}
                <table class="table table-sm">
                    <tr><td>Self-Dimer (Fwd)</td><td>{{ _dimer_bp(p.fwd_sequence) }}bp</td></tr>
                    <tr><td>Self-Dimer (Rev)</td><td>{{ _dimer_bp(p.rev_sequence) }}bp</td></tr>
                    <tr><td>Cross-Dimer</td><td>{{ _cross_dimer_bp(p.fwd_sequence, p.rev_sequence) }}bp</td></tr>
                    <tr class="{{ 'table-danger' if v.cross_dimer_3prime >= 3 else '' }}"><td><strong>3' Cross-Dimer</strong></td><td><strong>{{ v.cross_dimer_3prime }}bp</strong></td></tr>
                </table>
                {% if v.dimer_warning %}<div class="alert alert-warning">{{ v.dimer_warning }}</div>{% endif %}

                {% if v.probe_hairpin_tm or v.probe_self_dimer_dg or v.probe_fwd_dimer_dg or v.probe_rev_dimer_dg or v.probe_warning %}
                <h6 class="mt-3"><i class="bi-pin"></i> Probe Validation (qPCR)</h6>
                <table class="table table-sm">
                    {% if v.probe_hairpin_tm %}<tr><td>Probe Hairpin Tm</td><td>{{ "%.1f"|format(v.probe_hairpin_tm) }}°C</td></tr>{% endif %}
                    {% if v.probe_self_dimer_dg %}<tr><td>Probe Self-Dimer ΔG</td><td>{{ "%.1f"|format(v.probe_self_dimer_dg) }} kcal/mol</td></tr>{% endif %}
                    {% if v.probe_fwd_dimer_dg %}<tr><td>Probe-Fwd Cross-Dimer</td><td>{{ "%.1f"|format(v.probe_fwd_dimer_dg) }} kcal/mol</td></tr>{% endif %}
                    {% if v.probe_rev_dimer_dg %}<tr><td>Probe-Rev Cross-Dimer</td><td>{{ "%.1f"|format(v.probe_rev_dimer_dg) }} kcal/mol</td></tr>{% endif %}
                    <tr class="{{ 'table-danger' if not v.probe_tm_diff_ok else '' }}"><td>Probe-Primer Tm Diff</td><td>{{ '✅ PASS' if v.probe_tm_diff_ok else '❌ FAIL (5–10°C required)' }}</td></tr>
                </table>
                {% if v.probe_warning %}<div class="alert alert-warning small">{{ v.probe_warning }}</div>{% endif %}
                {% endif %}

                {% if (v.coverage_avg or 0) > 0 %}
                <h6 class="mt-3"><i class="bi-graph-up"></i> Coverage Analysis</h6>
                <table class="table table-sm">
                    <tr><td>Fwd Coverage</td><td><span class="{{ 'text-success' if (v.fwd_coverage_pct or 0) >= 90 else 'text-warning' if (v.fwd_coverage_pct or 0) >= 70 else 'text-danger' }}">{{ "%.1f"|format(v.fwd_coverage_pct or 0) }}%</span> ({{ v.coverage_total_seqs }}  sequences)</td></tr>
                    <tr><td>Rev Coverage</td><td><span class="{{ 'text-success' if (v.rev_coverage_pct or 0) >= 90 else 'text-warning' if (v.rev_coverage_pct or 0) >= 70 else 'text-danger' }}">{{ "%.1f"|format(v.rev_coverage_pct or 0) }}%</span></td></tr>
                    <tr><td>avgCoverage</td><td><strong>{{ "%.1f"|format(v.coverage_avg or 0) }}%</strong></td></tr>
                    <tr><td>Fwd 3' 3' Penalty</td><td>{{ "%.1f"|format(v.fwd_3prime_penalty or 0) }}</td></tr>
                    <tr><td>Rev 3' 3' Penalty</td><td>{{ "%.1f"|format(v.rev_3prime_penalty or 0) }}</td></tr>
                </table>
                {% endif %}
            </div>
        </div>
        {% endif %}
    </div>

    <div class="col-md-4">
        <div class="card mb-3">
            <div class="card-header fw-bold">Download</div>
            <div class="card-body">
                <a href="/api/primer/{{ p.primer_id }}?format=fasta" class="btn btn-success w-100 mb-2">Download FASTA</a>
                <a href="/api/primer/{{ p.primer_id }}?format=json" class="btn btn-info w-100">Download JSON</a>
            </div>
        </div>
        {% if v and ((v.blast_specificity_score or 0) > 0 or (v.blast_rev_target_hits or 0) > 0) %}
        <div class="card mb-3">
            <div class="card-header fw-bold">BLAST Specificity</div>
            <div class="card-body">
                <p>Specificity Score: <strong>{{ '%.1f'|format(v.blast_specificity_score or 0) }}%</strong></p>
                <table class="table table-sm mb-2">
                    <tr><td></td><td><small>FWD</small></td><td><small>REV</small></td></tr>
                    <tr><td>Target Hits</td><td>{{ v.blast_fwd_target_hits|default(0) }}</td><td>{{ v.blast_rev_target_hits|default(0) }}</td></tr>
                    <tr><td>Plant Hits</td><td>{{ v.blast_fwd_plant_hits|default(0) }}</td><td>{{ v.blast_rev_plant_hits|default(0) }}</td></tr>
                    <tr><td>Other Hits</td><td>{{ v.blast_fwd_other_hits|default(0) }}</td><td>{{ v.blast_rev_other_hits|default(0) }}</td></tr>
                </table>
                {% if v.blast_offtarget_top %}<p class="text-warning small">Off-target:  {{ v.blast_offtarget_top[:120] }}</p>{% endif %}
            </div>
        </div>
        {% endif %}

        {% if epcr %}
        <div class="card mb-3">
            <div class="card-header fw-bold"><i class="bi-diagram-3"></i> In Silico PCR Amplicons</div>
            <div class="card-body" style="max-height:400px;overflow-y:auto">
                <p class="small text-muted">Paired hits with convergent orientation, distance ≤ {{ 5000 }}bp</p>
                {% for a in epcr %}
                <div style="border-left:3px solid {{ '#198754' if a.is_target else '#dc3545' if a.is_plant else '#6c757d' }};padding:4px 8px;margin:4px 0;font-size:12px">
                    <div style="display:flex;justify-content:space-between">
                        <span style="font-weight:600;max-width:180px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="{{ a.seq_id }}">{{ a.seq_id }}</span>
                        <span style="font-weight:700;min-width:50px;text-align:right">{{ a.amp_len }}bp</span>
                    </div>
                    <div class="text-muted" style="font-size:10px;max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ a.desc }}</div>
                    <span class="badge bg-{{ 'success' if a.is_target else 'danger' if a.is_plant else 'secondary' }}" style="font-size:9px">{{ 'Target' if a.is_target else 'Plant' if a.is_plant else 'Other' }}</span>
                </div>
                {% endfor %}
                {% if epcr|length >= 50 %}<p class="small text-muted mt-1">Showing first 50 only</p>{% endif %}
            </div>
        </div>
        {% endif %}
        <div class="card">
            <div class="card-header fw-bold">Related Primers</div>
            <div class="card-body">
                <p class="text-muted">Other primer pairs for this species</p>
                <a href="/species/{{ p.species_name | urlencode }}" class="btn btn-outline-primary btn-sm">View All →</a>
            </div>
        </div>
    </div>
</div>
{% endblock %}''')


BROWSE_TEMPLATE = BASE_TEMPLATE.replace('{% block content %}{% endblock %}', '''{% block content %}
<h2 class="mt-4"><i class="bi-list"></i> Browse Species</h2>

<div class="row mb-3">
    <div class="col-md-4">
        <input type="text" class="form-control" id="filterInput" placeholder="Filter species name...">
    </div>
</div>

<div class="table-responsive">
<table class="table table-hover" id="speciesTable">
    <thead class="table-dark">
        <tr>
            <th>Species</th><th>Genus</th><th>Family</th><th>Priority</th><th>Primers</th><th>Avg Score</th>
        </tr>
    </thead>
    <tbody>
    {% for row in species_list %}
    <tr class="species-row">
        <td><a href="/species/{{ row.species_name | urlencode }}">{{ row.species_name }}</a></td>
        <td class="genus-cell">{{ row.genus }}</td>
        <td class="family-cell">{{ row.family }}</td>
        <td><span class="badge bg-{{ 'danger' if row.priority=='HIGH' else 'warning' if row.priority=='MEDIUM' else 'secondary' }}">{{ row.priority }}</span></td>
        <td>{{ row.primer_count }}</td>
        <td><span class="score-badge {{ 'recommended' if (row.avg_score or 0) >= 80 }}">{{ "%.0f"|format(row.avg_score or 0) }}</span></td>
    </tr>
    {% endfor %}
    </tbody>
</table>
</div>
<script src="/lib/virus-search.js?v=1"></script>
<script>
// Browse 页的物种过滤：ICTV/NCBI 互查 + 模糊（此前该输入框没有任何处理器）。
document.addEventListener('DOMContentLoaded', function () {
  var input = document.getElementById('filterInput');
  var table = document.getElementById('speciesTable');
  if (!input || !table) return;
  if (window.VirusSearch) VirusSearch.load();
  var rows = Array.prototype.slice.call(table.querySelectorAll('tbody tr')).map(function (tr) {
    return {tr: tr, name: (tr.cells[0] ? tr.cells[0].textContent : '').trim()};
  });
  input.addEventListener('input', function () {
    var q = input.value.trim();
    rows.forEach(function (r) {
      var show = !q || (window.VirusSearch ? VirusSearch.matches(q, r.name)
                                           : r.name.toLowerCase().indexOf(q.toLowerCase()) >= 0);
      r.tr.style.display = show ? '' : 'none';
    });
  });
});
</script>
{% endblock %}''')


# ======================================================================

DESIGN_TEMPLATE = BASE_TEMPLATE.replace('{% block content %}{% endblock %}', r'''{% block content %}
<div class="pvdb-hero mb-4">
    <p class="mb-1" style="font-size:11px;letter-spacing:.18em;text-transform:uppercase;color:rgba(255,255,255,.72)">
        PlantVirusDB · Primer Design
    </p>
    <h1 class="mb-2"><i class="bi-pencil-square"></i> Primer Design</h1>
    <p class="lead mb-0">
        Upload a FASTA file or paste sequences to design PCR / qPCR / LAMP / consensus primers online.
    </p>
</div>

<div class="row g-3 mb-3">
    <!-- Left: Upload FASTA File -->
    <div class="col-md-6">
        <div class="card h-100"><div class="card-body">
            <h5><i class="bi-file-earmark-arrow-up"></i> Upload FASTA File</h5>
            <div class="mb-3">
                <label class="form-label">Select FASTA file (.fa / .fasta / .fna)</label>
                <input type="file" id="fastaFileInput" class="form-control" accept=".fa,.fasta,.fna,.txt">
            </div>
            <button type="button" class="btn btn-outline-info btn-sm" onclick="loadExampleFasta()">
                <i class="bi-lightbulb"></i> Load TMV Example FASTA
            </button>
            <div class="form-text mt-1" id="fileInfo"></div>
        </div></div>
    </div>

    <!-- Right: Paste Sequences -->
    <div class="col-md-6">
        <div class="card h-100"><div class="card-body">
            <h5><i class="bi-clipboard"></i> Paste Sequences</h5>
            <textarea id="pasteSeqInput" class="form-control font-monospace" rows="8"
                style="font-size:13px; resize:vertical;"
                placeholder=">seq1&#10;ATGCGTACGTAGCTAGCTAGCATCGATCGTAGCTAGCTAGCTAGCTAGC&#10;>seq2&#10;ATGCGTACGTAGCTAGCATCGATCGTAGCTAGCTAGCTAGCTAGCTGA&#10;&#10;Supports FASTA format; plain sequences are auto-wrapped to FASTA"></textarea>
            <div class="mt-2 d-flex justify-content-between align-items-center">
                <small id="pasteCharCount" class="text-muted">0  bp, 0  seqs</small>
                <button type="button" class="btn btn-outline-info btn-sm" onclick="loadExamplePaste()">
                    <i class="bi-lightbulb"></i> Load TMV Example Sequence
                </button>
            </div>
        </div></div>
    </div>
</div>

<!-- Design Parameters -->
<div class="card mb-3"><div class="card-body">
    <div class="row g-3 align-items-end">
        <div class="col-md-3">
            <label class="form-label">Species Name (optional)</label>
            <input type="text" id="speciesNameInput" class="form-control" placeholder="e.g. Tobacco mosaic virus">
        </div>
        <div class="col-md-3">
            <label class="form-label">Design Mode</label>
            <select id="designModeSelect" class="form-select"
                    onchange="onDesignModeChange()">
                <option value="PCR">PCR Detection</option>
                <option value="qPCR">qPCR Real-time (+Probe)</option>
                <option value="LAMP">LAMP Six-Primer Sets</option>
                <option value="DEGENERATE">Degenerate Primers (varVAMP)</option>
                <option value="TILED">Tiled Amplicons (Olivar)</option>
                <option value="CONSENSUS">Consensus Primers (VHIRPrimerLab)</option>
            </select>
        </div>
        <div class="col-md-1">
            <label class="form-label" id="numPairsLabel">Primer Pairs</label>
            <input type="number" id="numPairsInput" class="form-control" value="5" min="1" max="20">
        </div>
        <div class="col-md-1">
            <label class="form-label">Prod Min</label>
            <input type="number" id="prodMinInput" class="form-control" value="250" min="60" max="2000">
        </div>
        <div class="col-md-1">
            <label class="form-label">Prod Max</label>
            <input type="number" id="prodMaxInput" class="form-control" value="1000" min="80" max="5000">
        </div>
        <div class="col-md-3 d-flex">
            <button type="button" class="btn btn-primary w-100 btn-lg" id="designBtn" onclick="submitDesign()">
                <i class="bi-rocket-takeoff"></i> Start Design
            </button>
        </div>
        <div class="col-12"><small class="text-muted" id="designModeHint"></small></div>
    </div>
</div></div>

<!-- Results -->
<div id="designStatusArea" style="display:none"></div>
<div id="designResultsArea"></div>

<script>
// ── TMV Example Sequence ──
var TMV_EXAMPLE = ">TMV_example|Tobacco_mosaic_virus_complete_genome" + "\n" +
    "GTATTTTTACAACAATTACCAACAACAACAAACAACAAACAACATTACAATTACTA" + "\n" +
    "TTTACAATTACAATGGCTTACACTAGATCAGCAATCGAGTTTCAAAATCAACAAGAA" + "\n" +
    "TCGACTACCTCTGCATCCGCCGGTTACGTGTCCAACGTTAGACAAGCCAACACGGCT" + "\n" +
    "ATCCAGCAGACTATAGCTAATCTACTCAACACTATCCGTGCTAACAACGCTAGCCAG" + "\n" +
    "TCAGAGTCAGCCTCTTTGTCAAGCGCTGACTACGAGACACTTCCTAACCCAAACCCA" + "\n" +
    "AAGCCCCCAACAATGAAGAGGCTCCTAACACTATCCTTTGAATCTGTACGCTCATGG" + "\n" +
    "TATGATGTAGATAATCCTACTAATCCTTTGTCAACTGACGATCCCGAGTTACTGTCT" + "\n" +
    "AAGGCGGTTGCTGATATGTGTGCTTCTGGTGACGCAATATCTGAATCAGATGAGTTC" + "\n" +
    "ATAGATGCAGTTCTCATTGCTGCGGCATTCCCTTCGTACTTCGTAAAATTCTCACTT" + "\n" +
    "CGTTTTAGAAGTCTCATATCTAAATTGATATCTCCTGCGAGGTTTGGACCTAAGGTT" + "\n" +
    "ATTAGAGAGTTTGAGAATTCAGTCGTTT" + "\n" +
    ">TMV_CP|capsid_protein_gene" + "\n" +
    "ATGTCTTACAGTATCACTACTCCATCTCAGTTCGTGTTCTTGTCATCAGCGTGGGCC" + "\n" +
    "GACCCAATAGAGTTAATTAATTTATGTACTAATGCCTTAGGAAATCAGTTTCAAACA" + "\n" +
    "CAACAAGCTCGAACTGTCGTTCAAAGACAATTCAGTGAGTGGAAACCTTCACCAGGT" + "\n" +
    "TCGACGGTGCGTTTTCCTGACAGTGACTTCAAGGTCTTATCTGATTCGACCGCCGCT" + "\n" +
    "TCGTATATACACACCAATACCATAGTCGAGATACAGTCCGCATCAGGAATCTACAAC" + "\n" +
    "CAGAATGCTATTTTGGACGTGTTCAATACTGGAAGTCA";

var TMV_CONSENSUS_EXAMPLE = [
    ">PV916762.1|Tobacco_mosaic_virus_complete_genome",
    "GTATTTTTACAACAATTACCAACAACAACAAACAACAAACAACATTACAATTACTATTTACAATTACAATGGCATACACA",
    "CAGACAGCTACCACATCAGCTTTGCTGGACACTGTCCGAGGAAATAACTCCTTGGTCAATGATCTAGCAAAGCGTCGTCT",
    "TTACGACACAGCGGTTGACGAGTTCAACGCTCGTGACCGCAGGCCCAAAGTGAACTTTTCAAAAGTGATAAGCGAGGAGC",
    "AGACGCTTATTGCTACCCGGGCGTATCCAGAATTCCAAATTACGTTTTATAATACGCAAAATGCCGTGCATTCACTTGCA",
    "GGTGGGTTGCGAACTTTAGAACTGGAATATCTGATGATGCAAATTCCCTACGGATCACTGACTTATGACATAGGTGGGAA",
    "TTTTGCATCACATCTGTTCAAGGGACGAGCATACGTTCACTGCTGCATGCCCAACCTGGACGTCCGCGACATTATGCGGC",
    "ACGAAGGCCAGAAAGACAGTATTGAACTTTACCTTTCTAGGCTAGAGAGAGGGGGAAAAACAGTCCCAAACTTCCAAAAG",
    "GAAGCATTTGACAGATATGCAGAAATTCCTGAGGACGCTGTCTGTCACAATACTATCCAGACATGTGAACATCAGCCAGT",
    "GCAGCAAACAGGCAGAGTGTATGCCATTGCGCTACACAGCTTATATGACATACCCGCTGATGAGTTCGGGGCGGCACTCT",
    "TGAGGAAAAACGTCCATACGTGCTATGCCGCTTTCCACTTCTCCGAGAATCTGCTTCTTGAAGATTCATACGTCAATTTG",
    "GACGAAATTAACGCGTGTTTTTCGCGTGATGGAGACAAATTGACCTTTTCTTTTGCATCTGAGAGTACTCTTAATTACTG",
    "TCATAGTTATTCTAATATTCTTAAGTATGTGTGCAAAACTTACTTCCCGGCCTCTAATAGAGAGGTTTACATGAAGGAGT",
    "TTTTAGTCACCAGGGTTAATACCTGGTTTTGTAAGTTTTCTAGAATAGATACATTTCTTTTGTATAAAGGAGTAGCCCAT",
    "AAAAGTGTAGATAGTGAGCAGTTTTATACTGCAATGGAAGACGCATGGCATTACAAAAAGACACTTGCAATGTGCAACAG",
    "CGAGAGAATTCTCCTTGAGGATTCATCATCAGTCAACTATTGGTTTCCCAAAATGAGGGATATGGTCATCGTACCATTAT",
    "TCGACATTTCTCTGGAGACTAGTAAGAGGACGCGCAAGGAAGTCTTAGTGTCCAAGGATTTCGTGTATACTGTACTTAAC",
    "CACATTCGGACGTACCAAGCCAAAGCTCTTACATACGCAAATGTTTTGTCCTTCGTCGAATCAATTAGATCGAGGGTAAT",
    "CATTAACGGTGTGACAGCGAGGTCTGAATGGGATGTGGACAAATCTTTGTTACAATCCTTATCCATGACGTTTTACCTGC",
    "ATACTAAGCTTGCCGTTCTTAAGGATGACTTACTTATTAGCAAGTTTAGTCTCGGTTCAAAAACGGTGTGTCAGCATGTG",
    "TGGGATGAGATTTCGCTGGCGTTTGGGAACGCTTTTCCCTCCGTGAAAGAGAGGCTCTTGAACAGGAAACTTATCAGAGT",
    "GGCAGGTGACGCATTAGAGATCAGGGTGCCTGATCTATATGTGACTTTCCACGACAGATTAGTGACTGAGTATAAAGCCT",
    "CTGTGGACATGCCTGCGCTTGACATCAGGAAGAAGATGGAAGAAACAGAAGTGATGTACAATGCACTCTCAGAGTTATCG",
    "GTGTTAAAGGAGTCTGACAAATTCGATGTTGATGTTTTTTCCCAGATGTGCCAATCTTTGGAAGTCGACCCTATGACTGC",
    "AGCGAAGGTTATAGTCGCGGTCATGAGCAACGAGAGTGGTCTGACTCTTACATTTGAACGACCCACAGAGGCGAATGTTG",
    "CGCTAGCTTTGCAAGATCAAGAGAAGGCCTCAGAAGGTGCTCTGGTAGTTACCTCAAGAGAAGTTGAAGAGCCTTCCATG",
    "AAGGGTTCGATGGCCAGAGGAGAGTTACAATTAGCAGGTCTTACTGGAGATCATCCTGAGTCATCCTATTCTAGGAACGA",
    "GGAGATAGAGTCTTTAGAGCAGTTTCACATGGCAACGGCAGATTCGTTAATTCGCAAGCAAATGAGTTCGATTGTGTACA",
    "CAGGTCCGATTAAAGTTCAACAAATGAAAAACTTTATCGATAGCCTGGTAGCATCACTATCTGCTGCGGTGTCGAATCTT",
    "GTCAAGATCCTCAAAGATACTGCTGCTATTGACCTTGAAACTCGTCAAAAGTTTGGAGTCTTGGATGTTGCATCTAGGAA",
    "GTGGTTGATTAAACCAACGGCCAAGAGTCATGCATGGGGTGTTGTTGAAACCCACGCGAGGAAGTATCATGTGGCACTTT",
    "TGGAATATGATGAGCAAGGTATAATAACATGCGACGATTGGAGAAGAGTAGCTGTCAGCTCTGAGTCTGTTGTTTATTCC",
    "GACATGGCGAAACTCAGAACTCTGCGCAGACTGCTTCGAAACGGTGAACCGCATGTCAGTAGCGCAAAGGTTGTTCTTGT",
    "GGACGGAGTTCCAGGTTGTGGGAAAACCAAAGAGATTCTTTCCAGAGTTAACTTTGACGAGGATCTGATTCTAGTACCTG",
    "GCAAGCAGGCCGCGGAGATGATCAGGAGACGTGCGAATTCCTCAGGGATTATTGTGGCCACGAAGGACAATGTTAGAACC",
    "GTTGATTCTTTCATGATGAATTTTGGGAAAACCGCACGCTGTCAGTTCAAGAGGTTATTCATTGATGAAGGATTGATGTT",
    "GCATACTGGTTGTGTTAATTTTCTTGTGGCGATGTCATTGTGCGAAGTTGCATACGTTTACGGTGACACACAGCAAATTC",
    "CATACATCAACAGAGTTTCAGGATTCCCGTACCCCGCCCATTTTGCCAAATTGGAAGTTGACGAGGTTGAGACACGCAGA",
    "ACCACACTCCGTTGTCCAGCCGATGTCACACACTATCTGAACAGGAGGTATGAGGGCTTTGTCATGAGTACTTCTTCGGT",
    "TAAGAAGTCTGTTTCGCAGGAGATGGTCAGCGGAGCCGCCGTGATCAATCCGATCTCAAAACCTTTGCATGGTAAGATCT",
    "TGACCTTTACCCAATCGGATAAAGAAGCTCTGCTTTCGAGAGGGTATTCAGATGTTCACACTGTGCATGAAGTGCAAGGC",
    "GAGACGTACTCAGATGTTTCACTAGTTAGGTTGACCCCTACACCAGTATCTATCATCTCAAGCGACAGTCCACATGTTTT",
    "GGTTGCATTGTCGAGGCATACTTGTTCGCTCAAGTACTACACTGTTGTTATGGATCCTTTAGTTAGTATTATTAGAGATT",
    "TAGAGAAACTTAGCTCGTACTTGTTAGATATGTATAAGGTTGATGCAGGAACACAATAGCAATTACAGATCGACTCGGTG",
    "TTCAAAGGTTCCAATCTTTTCGTGGCAGCGCCAAAGACTGGTGACATTTCTGATATGCAATTTTACTATGATAAGTGTCT",
    "CCCAGGTAACAGCACCATGATGAATAATTTTGATGCTGTTACCATGAGGTTGACTGACATCTCATTGAATGTCAAAGATT",
    "GCATATTGGATATGTCTAAGTCTGTTGCTGCGCCTAAAGATCAGATCAAACCACTAATACCTATGGTACGAACGGCGGCA",
    "GAAATGCCACGCCAGACTGGACTATTGGAAAATTTGGTGGCGATGATTAAAAGGAACTTTAACGCACCCGAGTTATCTGG",
    "CATCATTGATATTGAGAATACTGCATCCTTAGTTGTAGATAAGTTTTTCGACAGTTATTTGCTTAAAGAAAAAAGAAAAC",
    "CAAATAAAAATGTTTCTTTGTTCAGTAGAGAGTCTCTCAATAGATGGTTAGAAAAACAGGAGCAGGTGACAATAGGTCAG",
    "CTCGCGGATTTTGATTTTGTTGACTTGCCAGCAGTTGATCAGTACAGACACATGATCAAAGCACAACCAAAGCAGAAACT",
    "GGACACTTCAATCCAAACGGAGTACCCAGCTTTGCAGACGATTGTGTACCATCCCAAAAAGATCAACGCAATTTTTGGCC",
    "CATTGTTTAGCGAGCTTACTAGGCAATTACTGGACAGTGTCGATTCAAGCAGATTTTTGTTTTTTACAAGAAAGACACCG",
    "GCGCAGATTGAAGATTTCTTTGGAGATCTCGACAGTCACGTGCCGATGGATATCTTGGAGCTGGATATATCGAAATACGA",
    "CAAATCTCAGAATGAATTCCACTGTGCAGTAGAATACGAGATCTGGCGAAGATTGGGTTTTGAAGATTTCTTGGGAGAAG",
    "TTTGGAAGCAAGGGCATAGAAAGACCACCCTCAAGGATTATACCGCAGGTATCAAAACTTGCATCTGGTATCAAAGAAAG",
    "AGCGGGGACGTCACGACGTTCATTGGAAACACTGTGATCATTGCTGCATGTTTGGCCTCGATGCTTCCGATGGAGAAAAT",
    "AATCAAAGGAGCCTTTTGTGGTGACGATAGTCTGCTGTACTTCCCAAAGGGTTGTGAGTTTCCGGATGTACAACATTCCG",
    "CGAATCTTATGTGGAATTTTGAAGCAAAACTGTTTAAAAAACAATATGGATACTTTTGCGGAAGGTATGTGATACATCAC",
    "GATAGAGGATGCATTGTGTATTACGATCCTCTGAAGTTGATCTCGAAACTCGGTGCTAAACACATCAAGGATTGGGAACA",
    "CTTGGAGGAGTTCAGAAGGTCTCTTTGTGATGTTGCTGTTTCGTTGAACAATTGTGCGTATTACACACAGTTGGACGACG",
    "CTGTATGGGAGGTTCATAAGACCGCCCCTCCAGGTTCGTTTGTTTATAAAAGTCTGGTGAAGTATTTGTCCGATAAAGTT",
    "CTTTTTAGAAGTTTGTTTATAGATGGCTCTAGTTGTTAAAGGGAAAGTAAACATCAATGAGTTCATCGACCTGACAAAAA",
    "TGGAGAAGATCTTACCGTCGATGTTTACTCCTGTTAAGAGTGTTATGTGTTCCAAAGTTGATAAAATAATGGTTCATGAG",
    "AATGAATCATTGTCAGAGGTTAACCTTCTTAAAGGAGTTAAGCTCATTGATAGTGGATATGTCTGTTTAGCCGGTTTGGT",
    "CGTCACGGGCGAGTGGAACTTGCCTGATAATTGCAGGGGAGGTGTGAGCGTGTGTCTGGTGGACAAAAGGATGGAGAGAG",
    "CTGACGAGGCTACTCTCGGATCCTATTATACAGCAGCTGCAAAGAAAAGATTTCAGTTCAAGGTCGTACCCAATTATGCT",
    "ATAACCACCCAGGACGCGATGAAAAACGTTTGGCAGGTTTTAGTCAATATTAGAAATGTAAAGATGTCAGCGGGTTTCTG",
    "TCCGCTTTCTCTGGAGTTTGTGTCGGTATGTATCGTTTATAGAAATAATATAAAATTAGGTTTGAGAGAGAAAATTACAA",
    "ACGTGAGAGACGGAGGGCCCATGGAACTTACTGAAGAAGTTGTTGATGAGTTCATGGAAGATGTCCCTATGTCAATCAGG",
    "CTTGCAAAGTTCCGATCTCGAACCGGAAAAAAGAGTGATGTCCGTAAAGGGAAAAATAGTAGTAGTGATCGGTCACTGCC",
    "GAACAGGAACAGTAGAAATGTTAAAGAATTTGGAGGAATGAGTTTTAAAAAGAATAATTTAATCGATGAGGATTCGGAGA",
    "CTTACGTCGCCGAATCGGATTCGTTTTAAATATGTCTTACAATATCACAACTCCATCTCAGTTCGTGTTCTTGTCATCAG",
    "CATGGGCCGACCCAATAGAGTTAATTAATATATGTACTAATGCCTTAGGAAATCAGTTCCAAACACAACAAGCTCGAACT",
    "GTCGTTCAACGACAATTCAGTGAGGTGTGGAAACCTTCACCACAGGTAACTGTTAGATTCCCTGATAGCGACTTTAAGGT",
    "GTACAGGTATAATTCAGTATTAGACCCGTTAGTCACTGCACTGTTAGGTGCTTTTGACACTAGAAATAGAATAATAGAGG",
    "TTGAAAATCAGGCGAACCCGACGACTGCTGAAACGTTAGACGCTACTCGTAGAGTAGACGACGCGACGGTGGCCATAAGG",
    "AGCGCTATAAATAATTTAGTAGTAGAATTGATCAGAGGAACCGGATCTTACAATCGGAACTCTTTCGAGAGCTCTTCAGG",
    "TTTGGTCTGGAACTCTGGTCCTGCAACTTGAGGTAGTCAAGATGCATGATAAATAACGGATTGTGTCCGTAATCACACGT",
    "GGTGCGTACGATAACGCATAGTGTTTTTCCCTCCACTTAAATCGAAGGGTTGTGTCTTGGATCGCGCGAGTCAAATGTAT",
    "ATGGTGCATATACATCCGCAGGCACGTAATAAAGCGAGGGGTTCGAATCCCCCCGTTACCCCCGGTAGGGGCCCA",
    ">PV916761.1|Tobacco_mosaic_virus_complete_genome",
    "GTATTTTTACAACAATTACCAACAACAACAAACAACAAACAACATTACAATTACTATTTACAATTACAATGGCATACACA",
    "CAGACAGCTACCACATCAGCTTTGCTGGACACTGTCCGAGGAAATAACTCCTTGGTCAATGATCTAGCAAAGCGTCGTCT",
    "TTACGACACAGCGGTTGACGAGTTCAACGCTCGTGACCGCAGGCCCAAAGTGAACTTTTCAAAAGTGATAAGCGAGGAGC",
    "AGACGCTTATTGCTACCCGGGCGTATCCAGAATTCCAAATTACGTTTTATAATACGCAAAATGCCGTGCATTCACTTGCA",
    "GGTGGGTTGCGAACTTTAGAACTGGAATATCTGATGATGCAAATTCCCTACGGATCACTGACTTATGACATAGGTGGGAA",
    "TTTTGCATCACATCTGTTCAAGGGACGAGCATACGTTCACTGCTGCATGCCCAACCTGGACGTCCGCGACATTATGCGGC",
    "ACGAAGGCCAGAAAGACAGTATTGAACTTTACCTTTCTAGGCTAGAGAGAGGGGGAAAAACAGTCCCAAACTTCCAAAAG",
    "GAAGCATTTGACAGATATGCAGAAATTCCTGAGGACGCTGTCTGTCACAATACTATCCAGACATGTGAACATCAGCCAGT",
    "GCAGCAAACAGGCAGAGTGTATGCCATTGCGCTACACAGCTTATATGACATACCCGCTGATGAGTTCGGGGCGGCACTCT",
    "TGAGGAAAAACGTCCATACGTGCTATGCCGCTTTCCACTTCTCCGAGAATCTGCTTCTTGAAGATTCATACGTCAATTTG",
    "GACGAAATTAACGCGTGTTTTTCGCGTGATGGAGACAAATTGACCTTTTCTTTTGCATCTGAGAGTACTCTTAATTACTG",
    "TCATAGTTATTCTAATATTCTTAAGTATGTGTGCAAAACTTACTTCCCGGCCTCTAATAGAGAGGTTTACATGAAGGAGT",
    "TTTTAGTCACCAGGGTTAATACCTGGTTTTGTAAGTTTTCTAGAATAGATACATTTCTTTTGTATAAAGGAGTAGCCCAT",
    "AAAAGTGTAGATAGTGAGCAGTTTTATACTGCAATGGAAGACGCATGGCATTACAAAAAGACACTTGCAATGTGCAACAG",
    "CGAGAGAATTCTCCTTGAGGATTCATCATCAGTCAACTATTGGTTTCCCAAAATGAGGGATATGGTCATCGTACCATTAT",
    "TCGACATTTCTCTGGAGACTAGTAAGAGGACGCGCAAGGAAGTCTTAGTGTCCAAGGATTTCGTGTATACTGTACTTAAC",
    "CACATTCGGACGTACCAAGCCAAAGCTCTTACATACGCAAATGTTTTGTCCTTCGTCGAATCAATTAGATCGAGGGTAAT",
    "CATTAACGGTGTGACAGCGAGGTCTGAATGGGATGTGGACAAATCTTTGTTACAATCCTTATCCATGACGTTTTACCTGC",
    "ATACTAAGCTTGCCGTTCTTAAGGATGACTTACTTATTAGCAAGTTTAGTCTCGGTTCAAAAACGGTGTGTCAGCATGTG",
    "TGGGATGAGATTTCGCTGGCGTTTGGGAACGCTTTTCCCTCCGTGAAAGAGAGGCTCTTGAACAGGAAACTTATCAGAGT",
    "GGCAGGTGACGCATTAGAGATCAGGGTGCCTGATCTATATGTGACTTTCCACGACAGATTAGTGACTGAGTATAAAGCCT",
    "CTGTGGACATGCCTGCGCTTGACATCAGGAAGAAGATGGAAGAAACAGAAGTGATGTACAATGCACTCTCAGAGTTATCG",
    "GTGTTAAAGGAGTCTGACAAATTCGATGTTGATGTTTTTTCCCAGATGTGCCAATCTTTGGAAGTCGACCCTATGACTGC",
    "AGCGAAGGTTATAGTCGCGGTCATGAGCAACGAGAGTGGTCTGACTCTTACATTTGAACGACCCACAGAGGCGAATGTTG",
    "CGCTAGCTTTGCAAGATCAAGAGAAGGCCTCAGAAGGTGCTCTGGTAGTTACCTCAAGAGAAGTTGAAGAGCCTTCCATG",
    "AAGGGTTCGATGGCCAGAGGAGAGTTACAATTAGCAGGTCTTACTGGAGATCATCCTGAGTCATCCTATTCTAGGAACGA",
    "GGAGATAGAGTCTTTAGAGCAGTTTCACATGGCAACGGCAGATTCGTTAATTCGCAAGCAAATGAGTTCGATTGTGTACA",
    "CAGGTCCGATTAAAGTTCAACAAATGAAAAACTTTATCGATAGCCTGGTAGCATCACTATCTGCTGCGGTGTCGAATCTT",
    "GTCAAGATCCTCAAAGATACTGCTGCTATTGACCTTGAAACTCGTCAAAAGTTTGGAGTCTTGGATGTTGCATCTAGGAA",
    "GTGGTTGATTAAACCAACGGCCAAGAGTCATGCATGGGGTGTTGTTGAAACCCACGCGAGGAAGTATCATGTGGCACTTT",
    "TGGAATATGATGAGCAAGGTATAATAACATGCGACGATTGGAGAAGAGTAGCTGTCAGCTCTGAGTCTGTTGTTTATTCC",
    "GACATGGCGAAACTCAGAACTCTGCGCAGACTGCTTCGAAACGGTGAACCGCATGTCAGTAGCGCAAAGGTTGTTCTTGT",
    "GGACGGAGTTCCAGGTTGTGGGAAAACCAAAGAGATTCTTTCCAGAGTTAACTTTGACGAGGATCTGATTCTAGTACCTG",
    "GCAAGCAGGCCGCGGAGATGATCAGGAGACGTGCGAATTCCTCAGGGATTATTGTGGCCACGAAGGACAATGTTAGAACC",
    "GTTGATTCTTTCATGATGAATTTTGGGAAAACCGCACGCTGTCAGTTCAAGAGGTTATTCATTGATGAAGGATTGATGTT",
    "GCATACTGGTTGTGTTAATTTTCTTGTGGCGATGTCATTGTGCGAAGTTGCATACGTTTACGGTGACACACAGCAAATTC",
    "CATACATCAACAGAGTTTCAGGATTCCCGTACCCCGCCCATTTTGCCAAATTGGAAGTTGACGAGGTTGAGACACGCAGA",
    "ACCACACTCCGTTGTCCAGCCGATGTCACACACTATCTGAACAGGAGGTATGAGGGCTTTGTCATGAGTACTTCTTCGGT",
    "TAAGAAGTCTGTTTCGCAGGAGATGGTCAGCGGAGCCGCCGTGATCAATCCGATCTCAAAACCTTTGCATGGTAAGATCT",
    "TGACCTTTACCCAATCGGATAAAGAAGCTCTGCTTTCGAGAGGGTATTCAGATGTTCACACTGTGCATGAAGTGCAAGGC",
    "GAGACGTACTCAGATGTTTCACTAGTTAGGTTGACCCCTACACCAGTATCTATCATCTCAAGCGACAGTCCACATGTTTT",
    "GGTTGCATTGTCGAGGCATACTTGTTCGCTCAAGTACTACACTGTTGTTATGGATCCTTTAGTTAGTATTATTAGAGATT",
    "TAGAGAAACTTAGCTCGTACTTGTTAGATATGTATAAGGTTGATGCAGGAACACAATAGCAATTACAGATCGACTCGGTG",
    "TTCAAAGGTTCCAATCTTTTCGTGGCAGCGCCAAAGACTGGTGACATTTCTGATATGCAATTTTACTATGATAAGTGTCT",
    "CCCAGGTAACAGCACCATGATGAATAATTTTGATGCTGTTACCATGAGGTTGACTGACATCTCATTGAATGTCAAAGATT",
    "GCATATTGGATATGTCTAAGTCTGTTGCTGCGCCTAAAGATCAGATCAAACCACTAATACCTATGGTACGAACGGCGGCA",
    "GAAATGCCACGCCAGACTGGACTATTGGAAAATTTGGTGGCGATGATTAAAAGGAACTTTAACGCACCCGAGTTATCTGG",
    "CATCATTGATATTGAGAATACTGCATCCTTAGTTGTAGATAAGTTTTTCGACAGTTATTTGCTTAAAGAAAAAAGAAAAC",
    "CAAATAAAAATGTTTCTTTGTTCAGTAGAGAGTCTCTCAATAGATGGTTAGAAAAACAGGAGCAGGTGACAATAGGTCAG",
    "CTCGCGGATTTTGATTTTGTTGACTTGCCAGCAGTTGATCAGTACAGACACATGATCAAAGCACAACCAAAGCAGAAACT",
    "GGACACTTCAATCCAAACGGAGTACCCAGCTTTGCAGACGATTGTGTACCATCCCAAAAAGATCAACGCAATTTTTGGCC",
    "CATTGTTTAGCGAGCTTACTAGGCAATTACTGGACAGTGTCGATTCAAGCAGATTTTTGTTTTTTACAAGAAAGACACCG",
    "GCGCAGATTGAAGATTTCTTTGGAGATCTCGACAGTCACGTGCCGATGGATATCTTGGAGCTGGATATATCGAAATACGA",
    "CAAATCTCAGAATGAATTCCACTGTGCAGTAGAATACGAGATCTGGCGAAGATTGGGTTTTGAAGATTTCTTGGGAGAAG",
    "TTTGGAAGCAAGGGCATAGAAAGACCACCCTCAAGGATTATACCGCAGGTATCAAAACTTGCATCTGGTATCAAAGAAAG",
    "AGCGGGGACGTCACGACGTTCATTGGAAACACTGTGATCATTGCTGCATGTTTGGCCTCGATGCTTCCGATGGAGAAAAT",
    "AATCAAAGGAGCCTTTTGTGGTGACGATAGTCTGCTGTACTTCCCAAAGGGTTGTGAGTTTCCGGATGTACAACATTCCG",
    "CGAATCTTATGTGGAATTTTGAAGCAAAACTGTTTAAAAAACAATATGGATACTTTTGCGGAAGGTATGTGATACATCAC",
    "GATAGAGGATGCATTGTGTATTACGATCCTCTGAAGTTGATCTCGAAACTCGGTGCTAAACACATCAAGGATTGGGAACA",
    "CTTGGAGGAGTTCAGAAGGTCTCTTTGTGATGTTGCTGTTTCGTTGAACAATTGTGCGTATTACACACAGTTGGACGACG",
    "CTGTATGGGAGGTTCATAAGACCGCCCCTCCAGGTTCGTTTGTTTATAAAAGTCTGGTGAAGTATTTGTCCGATAAAGTT",
    "CTTTTTAGAAGTTTGTTTATAGATGGCTCTAGTTGTTAAAGGGAAAGTAAACATCAATGAGTTCATCGACCTGACAAAAA",
    "TGGAGAAGATCTTACCGTCGATGTTTACTCCTGTTAAGAGTGTTATGTGTTCCAAAGTTGATAAAATAATGGTTCATGAG",
    "AATGAATCATTGTCAGAGGTTAACCTTCTTAAAGGAGTTAAGCTCATTGATAGTGGATATGTCTGTTTAGCCGGTCTGGT",
    "CGTCACGGGCGAGTGGAACTTGCCTGATAATTGCAGGGGAGGTGTGAGCGTGTGTCTGGTGGACAAAAGGATGGAGAGAG",
    "CTGACGAGGCTACTCTCGGATCCTATTATACAGCAGCTGCAAAGAAAAGATTTCAGTTCAAGGTCGTACCCAATTATGCT",
    "ATAACCACCCAGGACGCGATGAAAAACGTTTGGCAGGTTTTAGTCAATATTAGAAATGTAAAGATGTCAGCGGGTTTCTG",
    "TCCGCTTTCTCTGGAGTTTGTGTCGGTATGTATCGTTTATAGAAATAATATAAAATTAGGTTTGAGAGAGAAAATTACAA",
    "ACGTGAGAGACGGAGGGCCCATGGAACTTACTGAAGAAGTTGTTGATGAGTTCATGGAAGATGTCCCTATGTCAATCAGG",
    "CTTGCAAAGTTCCGATCTCGAACCGGAAAAAAGAGTGATGTCCGTAAAGGGAAAAATAGTAGTAGTGATCGGTCACTGCC",
    "GAACAGGAACAGTAGAAATGTTAAAGAATTTGGAGGAATGAGTTTTAAAAAGAATAATTTAATCGATGAGGATTCGGAGA",
    "CTTACGTCGCCGAATCGGATTCGTTTTAAATATGTCTTACAATATCACAACTCCATCTCAGTTCGTGTTCTTGTCATCAG",
    "CATGGGCCGACCCAATAGAGTTAATTAATATATGTACTAATGCCTTAGGAAATCAGTTCCAAACACAACAAGCTCGAACT",
    "GTCGTTCAACGACAATTCAGTGAGGTGTGGAAACCTTCACCACAGGTAACTGTTAGATTCCCTGATAGCGACTTTAAGGT",
    "GTACAGGTATAATTCAGTATTAGACCCGTTAGTCACTGCACTGTTAGGTGCTTTTGACACTAGAAATAGAATAATAGAGG",
    "TTGAAAATCAGGCGAACCCGACGACTGCTGAAACGTTAGACGCTACTCGTAGAGTAGACGACGCGACGGTGGCCATAAGG",
    "AGCGCTATAAATAATTTAGTAGTAGAATTGATCAGAGGAACCGGATCTTACAATCGGAACTCTTTCGAGAGCTCTTCAGG",
    "TTTGGTCTGGAACTCTGGTCCTGCAACTTGAGGTAGTCAAGATGCATGATAAATAACGGATTGTGTCCGTAATCACACGT",
    "GGTGCGTACGATAACGCATAGTGTTTTTCCCTCCACTTAAATCGAAGGGTTGTGTCTTGGATCGCGCGAGTCAAATGTAT",
    "ATGGTGCATATACATCCGCAGGCACGTAATAAAGCGAGGGGTTCGAATCCCCCCGTTACCCCCGGTAGGGGCCCA",
    ">OP525281.1|Tobacco_mosaic_virus_complete_genome",
    "GTATATTTTACAACAATTACCAACAACAACAAACAACAAACAACATTACAATTACTATTTACAATTACAATGGCATACAC",
    "ACAGACAGCTACCACATCAGCTTTGCTGGACACTGTCCGAGGAAACAACTCCTTGGTCAATGATCTAGCAAAGCGTCGTC",
    "TTTACGACACAGCGGTTGAAGAGTTTAACGCTCGTGACCGCAGGCCCAAAGTGAACTTTTCAAAAGTAATAAGCGAGGAG",
    "CAGACGCTTATTGCTACCCGGGCGTATCCAGAATTCCAAATTACATTTTATAACACGCAAAATGCCGTGCATTCGCTTGC",
    "AGGTGGATTGCGATCTTTAGAACTGGAATATCTGATGATGCAAATTCCCTACGGATCATTGACTTATGACATAGGCGGGA",
    "ATTTTGCATCGCATCTGTTCAAGGGACGAGCATATGTACACTGCTGCATGCCCAACCTGGACGTTCGAGACATCATGCGG",
    "CATGAAGGCCAGAAAGACAGTATTGAACTATACCTTTCTAGGCTAGAGAGAGGGGGGAAAACAGTCCCCAACTTCCAAAA",
    "GGAAGCATTTGACAGATACGCAGAAATTCCTGAAGACGCTGTCTGTCACAATACTTTCCAGACATGCGAACATCAGCCGA",
    "TGCAACAATCAGGCAGAGTGTATGCCATTGCGCTACACAGCATATATGACATACCCGCTGATGAGTTCGGGGCAGCACTC",
    "TTGAGGAAAAATGTCCATACGTGCTATGCCGCTTTCCACTTCTCTGAGAACCTGCTTCTTGAAGATTCATACGTCAATCT",
    "GGACGAAATCAACGCGTGTTTTTCGCGCGATGGAGACAAGTTGACCTTTTCTTTTGCATCAGAGAGTACTCTTAATTACT",
    "GTCATAGTTATTCTAATATTCTTAAGTATGTGTGCAAAACTTACTTCCCGGCCTCTAATAGAGAGGTTTACATGAAGGAG",
    "TTTTTAGTCACCAGGGTTAATACCTGGTTTTGTAAGTTTTCTAGAATAGATACTTTTCTTTTGTACAAAGGTGTGGCCCA",
    "TAAAAGTGTAGATAGTGAGCAGTTTTATACTGCAATGGAAGACGCATGGCATTACAAAAAGACTCTTGCAATGTGCAACA",
    "GCGAGAGAATCCTCCTTGAGGATTCATCATCAGTCAATTACTGGTTTCCCAAAATGAGGGATATGGTCATCGTACCATTA",
    "TTCGACATTTCTTTGGAGACTAGTAAGAGGACGCGCAAGGAAGTCTTAGTGTCCAAGGATTTCGTGTTTACAGTGCTTAA",
    "CCACATTCGAACATACCAGGCAAAAGCTCTTACATACGCAAATGTTTTGTCCTTCGTCGAATCGATTCGATCGAGGGTAA",
    "TCATTAACGGTGTGACAGCGAGGTCCGAATGGGATGTGGACAAATCTTTGTTACAATCCTTGTCCATGACGTTTTACCTG",
    "CATACTAAGCTTGCCGTTCTAAAGGATGACTTACTGATTAGCAAGTTTAGTCTCGGTTCGAAAACGGTGTGCCAGCATGT",
    "GTGGGATGAGATTTCACTGGCGTTTGGGAACGCATTTCCCTCCGTGAAAGAGAGGCTCTTGAACAGGAAACTTATCAGAG",
    "TGGCAGGCGACGCACTAGAGATCAGGGTGCCTGATCTATATGTGACCTTCCACGACCGATTAGTGACTGAGTACAAGGCC",
    "TCTGTGGACATGCCTGCGCTTGACATTAGGAAGAAGATGGAAGAAACGGAAGTGATGTACAATGCACTTTCAGAGTTATC",
    "GGTGTTAAGGGAGTCTGACAAATTCGATGTTGATGTTTTTTCCCAGATGTGCCAATCTTTGGAAGTTGACCCGATGACGG",
    "CAGCGAAGGTTATAGTCGCGGTCATGAGCAATGAGAGCGGTCTGACTCTCACATTCGAACGACCTACTGAGGCGAATGTT",
    "GCGCTAGCTTTACAGGATCAAGAAAAGGCTTCAGAAGGTGCTTTGGTAGTTACCTCAAGAGAAGTTGAAGAACCGTCCAT",
    "GAAGGGTTCGATGGCCAGAGGAGAGTTACAATTAGCTGGTCTTGCTGGAGATCATCCGGAGTCGTCCTATTCTAGGAACG",
    "AGGAGATAGAGTCTTTAGAGCAGTTTCATATGGCAACGGCAGATTCGTTAATTCGTAAGCAGATTAGCTCGATTGTGTAC",
    "ACGGGTCCGATTAAAGTTCAGCAAATGAAAAACTTTATCGATAGCCTGGTAGCATCACTATCTGCTGCGGTGTCGAATCT",
    "CGTCAAGATCCTCAAAGATACAGCTGCTATTGACCTTGAAACCCGTCAAAAGTTTGGAGTCTTGGATGTTGCATCTAGGA",
    "AGTGGTTAATTAAACCAACGGCCAAGAGTCATGCATGGGGTGTTGTTGAAACCCACGCGAGGAAGTATCATGTGGCGCTT",
    "CTGGAATATGATGAGCAGGGTGTGGTGACATGCGATGATTGGAGAAGAGTAGCTGTCAGCTCTGAGTCTGTTGTTTATTC",
    "CGACATGGCGAAACTCAGAACTCTGCGCAGACTGCTTCGAAACGGAGAACCGCATGTCAGTAGCGCAAAGGTTGTTCTTG",
    "TGGACGGAGTTCCGGGCTGTGGAAAAACCAAAGAAATTCTTTCCAGGGTTAATTTTGATGAAGATCTAATTTTAGTACCT",
    "GGGAAGCAAGCTGCTGAAATGATCAGAAGACGTGCGAATTCCTCAGGGATTATTGTGGCCACGAAGGACAACGTTAAAAC",
    "CGTTGATTCTTTCATGATGAATTTTGGGAAAAGCACACGCTGTCAGTTCAAGAGGTTATTCATTGATGAAGGGTTGATGT",
    "TGCATACTGGTTGTGTTAATTTTCTTGTGGCGATGTCATTGTGCGAAATTGCATATGTTTACGGAGACACACAGCAGATT",
    "CCATACATCAATAGAGTTTCAGGATTCCCGTACCCCGCCCATTTTGCCAAATTGGAAGTTGACGAGGTGGAAACACGCAG",
    "AACTACTCTCCGTTGTCCAGCCGATGTCACACATTATCTGAACAGGAGATATGAGGGCTTTGTCATGAGCACTTCTTCGG",
    "TTAAAAAGTCTGTTTCGCAGGAGATGGTCGGCGGAGCCGCCGTGATCAATCCGATCTCAAAACCCTTGCATGGCAAGATC",
    "CTGACTTTTACCCAATCGGATAAAGAAGCTCTGCTTTCAAGAGGGTATTCAGATGTTCACACTGTGCATGAAGTGCAAGG",
    "CGAGACATACTCTGATGTTTCACTAGTTAGGCTAACCCCTACACCAGTCTCCATCATTGCAGGAGACAGCCCACATGTTT",
    "TGGTCGCATTGTCAAGGCACACCTGTTCGCTCAAGTACTACACTGTTGTTATGGATCCTTTAGTTAGTATCATTAGAGAT",
    "CTAGAGAAACTTAGCTCGTACTTGTTAGATATGTATAAGGTCGATGCAGGAACACAATAGCAATTACAGATTGACTCGGT",
    "GTTCAAAGGTTCCAATCTTTTTGTGGCAGCGCCAAAGACTGGTGATATTTCTGATATGCAGTTTTACTATGATAAGTGTC",
    "TCCCAGGCAACAGCACCATGATGAATAATTTTGATGCTGTTACCATGAGGTTGACTGACATTTCATTGAATGTCAAAGAT",
    "TGCATATTGGATATGTCTAAGTCTGTTGCTGCGCCTAAGGATCAAATCAAACCACTAATACCTATGGTACGAACGGCGGC",
    "AGAAATGCCACGCCAGACTGGACTATTGGAAAATTTAGTGGCGATGATTAAAAGGAACTTTAACGCACCCGAGTTGTCTG",
    "GCATCATTGATATTGAAAATACTGCATCTTTAGTTGTAGATAAGTTTTTCGATAGTTATTTGCTTAAAGAAAAAAGAAAA",
    "CCAAATAAAAATGTTTCTTTGTTCAGTAGAGAGTCTCTCAATAGATGGTTAGAAAAGCAGGAACAGGTAACAATAGGCCA",
    "GCTCGCAGATTTTGATTTTGTAGATTTGCCAGCAGTTGATCAGTACAGACACATGATCAAAGCACAACCCAAGCAAAAAT",
    "TGGACACTTCAATCCAAACGGAGTACCCGGCTTTGCAGACGATTGTGTACCATTCGAAAAAGATCAATGCAATATTTGGC",
    "CCGTTGTTTAGTGAGCTTACTAGGCAATTACTGGACAGTGTTGATTCGAGCAGATTTTTGTTTTTCACAAGAAAGACACC",
    "AGCGCAGATTGAGGATTTCTTCGGAGATCTCGACAGTCATGTGCCGATGGATGTCTTGGAGCTGGATATATCAAAATACG",
    "ACAAATCTCAGAATGAATTCCACTGTGCAGTAGAATACGAGATCTGGCGAAGATTGGGTTTTGAAGACTTCTTGGGAGAA",
    "GTTTGGAAACAAGGGCATAGAAAGACCACCCTCAAGGATTATACCGCAGGTATCAAAACTTGCATCTGGTATCAAAGAAA",
    "GAGTGGGGACGTCACGACATTCATTGGAAACACTGTGATCATTGCTGCATGTTTGGCCTCGATGCTTCCGATGGAGAAAA",
    "TAATCAAAGGAGCCTTTTGTGGTGACGATAGTCTGCTGTACTTCCCAAAGGGTTGTGAGTTTCCGGATGTGCAACACTCC",
    "GCGAATCTTATGTGGAATTTTGAAGCAAAACTGTTTAAAAAACAGTATGGATACTTTTGCGGAAGATATGTAATACATCA",
    "CGACAGAGGATGCATTGTGTATTACGATCCTCTAAAGTTGATCTCGAAACTTGGCGCTAAACACATCAAGGATTGGGAAC",
    "ACTTGGAGGAGTTCAGAAGGTCTCTTTGTGATGTTGCTGTTTCGTTGAACAATTGTGCGTATTACACACAGTTGGACGAC",
    "GCTGTATGGGAGGTTCATAAGACCGCCCCTCCAGGTTCGTTTGTTTATAAAAGTCTGGTGAAGTATTTGTCTGATAAAGT",
    "TCTTTTTAGAAGTTTGTTTATAGATGGCTCTAGTTGTTAAAGGAAAAGTGAATATCAATGAGTTTATCGACCTGACAAAA",
    "ATGGAGAAGATCTTACCGTCGATGTTTACCCCTGTAAAGAGTGTCATGTGTTCCAAAGTTGATAAAATAATGGTTCATGA",
    "GAATGAGTCATTGTCAGAGGTGAACCTTCTTAAAGGAGTTAAGCTTATTGATAGTGGATACGTCTGTTTAGCCGGTTTGG",
    "TCGTCACGGGCGAGTGGAACTTGCCTGACAATTGCAGAGGAGGTGTGAGCGTGTGTCTGGTGGACAAAAGGATGGAAAGA",
    "GCCGACGAGGCCACTCTCGGATCTTACTACACAGCAGCTGCAAAGAAAAGATTTCAGTTCAAGGTCGTTCCCAATTATGC",
    "TATAACCACCCAGGACGCGATGAAAAACGTCTGGCAAGTTTTAGTTAATGTTAGAAATGTGAAGATGTCAGCGGGTTTCT",
    "GTCCGCTTTCTCTGGAGTTTGTGTCGGTGTGTATTGTTTATAGAAATAATATAAAATTAGGTTTGAGAGAGAAGATTACA",
    "AACGTGAGAGACGGAGGGCCCATGGAACTTACAGAAGAAGTCGTTGATGAGTTCATGGAAGATGTCCCTATGTCAATCAG",
    "GCTTGCAAAGTTTCGATCTCGAACCGGAAAAAAGAGTGATGTCCGTAAAGGGAAAAATAGTAGTAGTGATCGGTCAGTGC",
    "CGAACAAGAACTATAGAAATGTTAAGGATTTTGGAGGAATGAGTTTTAAAAAGAATAATTTAATCGATGATGATTCGGAG",
    "GCTACTGTCGCCGAATCGGATTCGTTTTAAATATGTCTTACAGTATCACTACTCCATCCCAGTTCGTGTTCTTGTCATCA",
    "GCGTGGGCCGACCCAATAGAGTTAATTAATTTATGTACTAATGCCTTAGGAAATCAGTTTCAAACACAACAAGCTCGAAC",
    "TGTCGTTCAAAGACAATTCAGTGAGGTGTGGAAACCTTCACCACAAGTAACTGTTAGGTTCCCTGACAGTGACTTTAAGG",
    "TGTACAGGTACAATGCGGTATTAGACCCGCTAGTCACAGCACTGTTAGGTGCATTCGACACTAGAAATAGAATAATAGAA",
    "GTTGAAAATCAGGCGAACCCCACGACTGCCGAAACGTTAGATGCTACTCGTAGAGTAGACGACGCAACGGTGGCCATAAG",
    "GAGCGCGATAAATAATTTAATAGTAGAATTGATCAGAGGAACCGGATCTTATAATCGGAGCTCTTTCGAGAGCTCTTCTG",
    "GTTTGGTTTGGACCTCTGGTCCTGCAACTTGAGGTAGTCAAGATGCATAATAAATAACGGATTGTGTCCGTAATCACACG",
    "TGGTGCGTACGATAACGCATAGTGTTTTTCCCTCCACTTAAATCGAAGGGTTGTGTCTTGGATCGCGCGGGTCAAATGTA",
    "TATGGTGCATATACATCCGCAGGCACGTAATAAAGCGAGGGGTTCGAATCCCCCCGTTACCCCCGGTAGGGGCCCA",
    ">OR820564.1|Tobacco_mosaic_virus_complete_genome",
    "ATTACCAACAACAACAAACAACAAACAACATTACAATTACTATTTACAATTACAATGGCATACACACAGACAGCTACCAC",
    "ATCAGCTTTGCTGGACACTGTCCGAGGAAACAACTCCTTGGTCAATGATCTAGCAAAGCGTCGTCTTTACGACACAGCGG",
    "TTGAAGAGTTTAACGCTCGTGACCGCAGGCCCAAAGTGAACTTTTCAAAAGTAATAAGCGAGGAGCAGACGCTTATTGCT",
    "ACCCGGGCGTATCCAGAATTCCAAATTACATTTTATAACACGCAAAATGCCGTGCATTCGCTTGCAGGTGGATTGCGATC",
    "TTTAGAACTGGAATATCTGATGATGCAAATTCCCTACGGATCATTGACTTATGACATAGGCGGGAATTTTGCATCGCATC",
    "TGTTCAAGGGACGAGCATATGTACACTGCTGCATGCCCAACCTGGACGTTCGAGACATCATGCGGCATGAAGGCCAGAAA",
    "GACAGTATTGAACTATACCTTTCTAGGCTAGAGAGAGGGGGGAAAACAGTCCCCAACTTCCAAAAGGAAGCATTTGACAG",
    "ATACGCAGAAATTCCTGAAGACGCTGTCTGTCACAATACTTTCCAGACATGCGAACATCAGCCGATGCAGCAATCAGGCA",
    "GAGTGTATGCCATTGCGCTACACAGCATATATGACATACCCGCTGATGAGTTCGGGGCGGCACTCTTGAGGAAAAATGTC",
    "CATACGTGCTATGCCGCTTTCCACTTCTCTGAGAACCTGCTTCTTGAAGATTCATACGTCAATTTGGACGAAATCAACGC",
    "GTGTTTTTCGCGCGATGGAGACAAGTTGACCTTTTCTTTTGCATCAGAGAGTACTCTTAATTACTGTCATAGTTATTCTA",
    "ATATTCTTAAGTATGTGTGCAAAACTTACTTCCCGGCCTCTAATAGAGAGGTTTACATGAAGGAGTTTTTAGTCACCAGG",
    "GTTAATACCTGGTTTTGTAAGTTTTCTAGAATAGATACTTTTCTTTTGTACAAAGGTGTGGCCCATAAAAGTGTAGATAG",
    "TGAGCAGTTTTATACTGCAATGGAAGACGCATGGCATTACAAAAAGACTCTTGCAATGTGCAACAGCGAGAGAATCCTCC",
    "TTGAGGATTCATCATCGGTCAATTACTGGTTTCCCAAAATGAGGGATATGGTCATCGTACCATTATTCGACATTTCTTTG",
    "GAGACTAGTAAGAGGACGCGCAAGGAAGTCTTAGTGTCCAAGGATTTCGTGTTTACAGTGCTTAACCACATTCGAACATA",
    "CCAGGCGAAAGCTCTTACATACGCAAATGTTTTGTCCTTCGTCGAATCGATTCGATCGAGGGTAATCATTAACGGTGTGA",
    "CAGCGAGGTCCGAATGGGATGTGGACAAATCTTTGTTACAATCCTTGTCCATGACGTTTTACCTACATACTAAGCTTGCC",
    "GTTCTAAAGGATGACTTACTGATTAGCAAGTTTAGTCTCGGTTCAAAAACGGTGTGCCAGCATGTGTGGGATGAGATTTC",
    "GCTGGCGTTTGGGAACGCGTTTCCCTCCGTGAAAGAGAGGCTCTTGAACAGGAAACTTATCAGAGTGGCAGGCGACGCAT",
    "TAGAGATCAGGGTGCCTGATTTATATGTGACCTTCCACGACAGATTAGTGACTGAGTACAAGACCTCTGTGGACATGCCT",
    "GCGCTTGACATTAGGAAAAAGATGGAAGAAACGGAAGTGATGTACAATGCACTTTCAGAGTTATCGGTGTTAAGGGAGTC",
    "TGACAAATTCGATGTTGATGTTTTTTCCCAGATGTGCCAATCTTTGGAAGTTGACCCAATGACGGCAGCGAAGGTTATAG",
    "TCGCGGTCATGAGCAATGAGAGCGGTCTGACTCTCACATTTGAACGACCTACTGAGGCGAATGTTGCGCTAGCTTTACAG",
    "GATCAAGAGAAGGCTTCAGAAGGTGCTTTGGTAGTTACCTCAAGAGAAGTTGAAGAACCGTCCATGAAGGGTTCGATGGC",
    "CAGAGGAGAGTTACAATTAGCTGGTCTTGCTGGAGATCATCCGGAGTCGTCCTATTCTAGGAACGAGGAGATAGAGTCTT",
    "TAGAGCAGTTTCATATGGCAACGGCAGATTCGTTAATTCGTAAGCAGATGAGCTCGATTGTGTACACGGGTCCGATTAAA",
    "GTTCAGCAAATGAAAAACTTTATCGATAGCCTGGTAGCATCACTGTCTGCTGCGGTGTCGAATCTCGTCAAGATCCTCAA",
    "AGATACAGCTGCTATTGACCTTGAAACCCGTCAAAAGTTTGGAGTCTTGGATGTCGCATCTAGGAAGTGGTTAATCAAAC",
    "CAACGGCCAAGAGTCATGCATGGGGTGTTGTTGAAACCCACGCGAGGAAGTATCATGTGGCGCTTTTGGAATATGATGAG",
    "CAGGGTGTGGTGACATGCGATGATTGGAGAAGAGTAGCTGTCAGCTCTGAGTCTGTTGTTTATTCCGACATGGCGAAACT",
    "CAGAACTCTGCGTAGACTGCTTCGAAACGGAGAACCGCATGTCAGTAGCGCAAAGGTTGTTCTTGTGGACGGAGTTCCGG",
    "GCTGTGGAAAAACCAAAGAAATTCTTTCCAGGGTTAATTTTGATGAAGATCTAATTTTAGTACCTGGGAAGCAAGCCGCG",
    "GAAATGATCAGAAGACGTGCGAATTCCTCAGGGATTATTGTGGCCACGAAGGACAACGTTAAAACCGTTGATTCTTTCAT",
    "GATGAATTTTGGGAAAAGCACACGCTGTCAGTTCAAGAGGTTATTCATTGATGAAGGGTTAATGTTGCATACTGGTTGTG",
    "TTAATTTTCTTGTGGCGATGTCATTGTGCGAAATTGCATATGTTTACGGAGACACACAGCAGATTCCATACATCAATAGA",
    "GTTTCAGGATTCCCGTACCCCGCCCATTTTTCCAAATTGGAAGTTGACGAGGTGGAGACACGCAGAACTACTCTCCGTTG",
    "TCCAGCCGATGTCACACATTATCTGAACAGGAGATATGAGGGTTTTGTCATGAGCACTTCTTCGGTTAAAAAGTCTGTTT",
    "CGCAGGAGATGGTCGGCGGAGCCGCCGTGATCAATCCGATCTCAAAACCCTTGCATGGCAAGATCCTGACTTTTACCCAA",
    "TCGGATAAAGAAGCTCTGCTTTCAAGAGGGTATTCAGATGTTCACACTGTGCATGAAGTGCAAGGCGAGACATACTCTGA",
    "TGTTTCACTAGTTAGGTTAACCCCTACACCAGTCTCCATCATTGCAGGAGACAGCCCACATGTTTTGGTCGCATTGTCAA",
    "GGCACACCTGTTCGCTCAAGTACTACACTGTTGTTATGGATCCTTTAGTTAGTATCATTAGAGATCTAGAGAAACTTAGC",
    "TCGTACTTGTTAGATATGTATAAGGTCGATGCAGGAACACAATAGCAATTACAGATTGACTCGGTGTTCAAAGGTTCCAA",
    "TCTTTTTGTGGCAGCGCCAAAGACTGGTGATATTTCTGATATGCAGTTTTACTATGATAAGTGTCTCCCAGGCAACAGCA",
    "CCATGATGAATAATTTTGATGCTGTTACCATGAGGTTGACTGACATTTCATTGAATGTCAAAGATTGCATATTGGATATG",
    "TCTAAGTCTGTTGCTGCGCCTAAGGATCAAATCAAACCACTAATACCTATGGTACGAACGGCGGCAGAAATGCCACGCCA",
    "GACTGGACTATTGGAAAATTTAGTGGCGATGATTAAAAGGAACTTTAACGCACCCGAGTTGTCTGGCATCATTGATATTG",
    "AAAATACTGCATCTTTAGTTGTAGATAAGTTTTTCGATAGTTATTTGCTTAAAGAAAAAAGAAAACCAAATAAAAATGTT",
    "TCTTTGTTCAGTAGAGAGTCTCTCAATAGATGGTTAGAAAAGCAGGAACAGGTAACAATAGGCCAGCTCGCAGATTTTGA",
    "TTTTGTGGATTTGCCAGCAGTTGATCAGTACAGACACATGATCAAAGCACAACCCAAGCAAAAATTGGACACTTCAATCC",
    "AAACGGAGTACCCGGCTTTGCAGACGATTGTGTACCATTCAAAAAAGATCAATGCAATATTTGGCCCGTTGTTTAGTGAG",
    "CTTACTAGGCAATTACTGGACAGTGTTGATTCGAGCAGATTTTTGTTTTTCACAAGAAAGACACCAGCGCAGATTGAGGA",
    "TTTCTTCGGAGATCTCGACAGTCATGTGCCGATGGATGTCTTGGAGCTGGATATATCAAAATACGACAAATCTCAGAATG",
    "AATTCCACTGTGCAGTAGAATACGAGATCTGGCGAAGATTGGGTTTTGAAGACTTCTTGGGAGAAGTTTGGAAACAAGGG",
    "CATAGAAAGACCACCCTCAAGGATTATACCGCAGGTATCAAAACTTGCATCTGGTATCAAAGAAAGAGCGGGGACGTCAC",
    "GACGTTCATTGGAAACACTGTGATCATTGCTGCATGTTTGGCCTCGATGCTTCCGATGGAGAAAATAATCAAAGGAGCCT",
    "TTTGTGGTGACGATAGTCTGCTGTACTTCCCAAAGGGTTGTGAGTTTCCGGATGTGCAACACTCCGCGAATCTTATGTGG",
    "AATTTTGAAGCAAAACTGTTTAAAAAACAGTATGGATACTTTTGCGGAAGATATGTAATACATCACGACAGAGGATGCAT",
    "TGTGTATTACGATCCCCTAAAGTTAATCTCGAAACTTGGTGCTAAACACATCAAGGATTGGGAACACTTGGAGGAGTTCA",
    "GAAGGTCTCTTTGTGATGTTGCTGTGTCGTTGAACAATTGTGCGTATTACACACAGTTGGACGACGCTGTATGGGAGGTT",
    "CATAAGACCGCCCCTCCAGGTTCGTTTGTTTATAAAAGTTTGGTGAAGTATTTGTCTGATAAAGTTCTTTTTAGAAGTTT",
    "GTTTATAGATGGCTCTAGTTGTTAAAGGAAAAGTGAATATCAATGAGTTTATCGACCTGACAAAAATGGAGAAGATCTTA",
    "CCGTCGATGTTTACCCCTGTAAAGAGTGTCATGTGTTCCAAAGTTGATAAAATAATGGTTCATGAGAACGAGTCATTGTC",
    "AGAGGTGAACCTTCTTAAAGGAGTTAAGCTTATTGATAGTGGATACGTCTGTTTAGCCGGTTTGGTCGTCACGGGCGAGT",
    "GGAACTTGCCTGACAACTGCAGAGGAGGTGTGAGCGTGTGTCTGGTGGACAAAAGGATGGAAAGAGCCGACGAGGCCACT",
    "CTCGGATCTTACTACACAGCAGCTGCAAAGAAAAGATTTCAGTTCAAGGTCGTTCCCAATTATGCTATAACCACCCAGGA",
    "CGCGATGAAAAACGTCTGGCAAGTTTTAGTTAATATTAGAAATGTGAAGATGTCAGCGGGTTTCTGTCCGCTTTCTCTGG",
    "AGTTTGTGTCGGTGTGTATTGTTTATAAAAATAATATAAAATTAGGTTTGAGAGAGAAGATTACAAACGTGAGAGACGGA",
    "GGGCCCATGGAACTTACAGAAGAAGTCGTTGATGAGTTCATGGAAGATGTCCCTATGTCAATCAGGCTTGCAAAGTTTCG",
    "ATCTCGAACCGGAAAAAAGAGTGATGTCCGTAAAGGGAAAAATAGTAGTAGTGATCGGTCAGTGCCGAACAAGAACTATA",
    "GAAATGTTAAGGATTTTGGAGGAATGAGTTTTAAAAAGAATAATTTAATCGATGATGATTCGGAGGCTACTGTCGCCGAA",
    "TCGGATTCGTTTTAAATATGTCTTACAGTATCACTACTCCATCTCAGTTCGTGTTCTTGTCATCAGCATGGGCCGACCCA",
    "ATAGAGTTAATTAATTTATGTACTAATGCCTTAGGAAATCAGTTTCAAACACAACAAGCTCGAACTGTCGTTCAAAGACA",
    "ATTCAGTGAGGTGTGGAAACCTTCACCACAAGTAACTGTTAGGTTCCCTGACAGTGACTTTAAGGTGTACAGGTACAATG",
    "CGGTATTAGACCCGCTAGTCACTGCACTGTTAGGTGCATTCGACACTAGAAATAGAATAATAGAAGTTGAAAATCAGGCG",
    "AACCCCACGACTGCCGAAACGTTAGATGCTACTCGTAGAGTAGACGACGCAACGGTGGCCATAAGGAGCGCGATAAATAA",
    "TTTAATAGTAGAATTGATCAGAGGAACCGGATCTTATAATCGGAGCTCTTTCGAGAGCTCTTCTGGTTTGGTTTGGACCT",
    "CTGGTCCTGCAACTTGAGGTAGTCAAGATGCATAATAAATAACGGATTGTGTCCGTAATCACACGTGATGCGTACGATAA",
    "CGCATAGTGTTTTTCCCTCCACTTAAATCGAAGGGTTGTGTCTTGGATCGCGCGGGTCAAATGTATATGGTTCATATACA",
    "TCCGCAGGCACGTAATAAAGCGAGGGGTTCGAATCCCCCCGTTACCCCCGGTAGGGGCC",
].join("\n");

function exampleFasta() {
    var m = document.getElementById('designModeSelect').value;
    return (m === 'CONSENSUS') ? TMV_CONSENSUS_EXAMPLE : TMV_EXAMPLE;
}
function loadExamplePaste() {
    document.getElementById('pasteSeqInput').value = exampleFasta();
    updatePasteCount();
}
function loadExampleFasta() {
    // Create a Blob and programmatically set it as the file
    var consensus = document.getElementById('designModeSelect').value === 'CONSENSUS';
    var fname = consensus ? 'TMV_4_genomes.fasta' : 'TMV_example.fasta';
    document.getElementById('speciesNameInput').value = 'Tobacco mosaic virus (TMV)';
    var blob = new Blob([exampleFasta()], {type: 'text/plain'});
    var file = new File([blob], fname, {type: 'text/plain'});
    var dt = new DataTransfer();
    dt.items.add(file);
    document.getElementById('fastaFileInput').files = dt.files;
    document.getElementById('fileInfo').textContent = fname + ' (\u5df2\u52a0\u8f7d\u793a\u4f8b)';
}

// Paste char counter
function updatePasteCount() {
    var raw = document.getElementById('pasteSeqInput').value;
    var clean = raw.replace(/[^ATGCatgc]/g, '');
    var nSeqs = (raw.match(/^>/gm) || []).length || (raw.trim() ? 1 : 0);
    document.getElementById('pasteCharCount').textContent = (clean.length || 0) + ' \u78b1\u57fa, ' + nSeqs + ' \u6761\u5e8f\u5217';
}
document.getElementById('pasteSeqInput').addEventListener('input', updatePasteCount);

// File input info
document.getElementById('fastaFileInput').addEventListener('change', function() {
    var f = this.files[0];
    document.getElementById('fileInfo').textContent = f ? (f.name + ' (' + (f.size/1024).toFixed(1) + ' KB)') : '';
});

var _lastJobId = null;

function onDesignModeChange() {
    var m = document.getElementById('designModeSelect').value;
    if (m === 'LAMP') {
        document.getElementById('numPairsInput').value = 5;
        document.getElementById('prodMinInput').value = 120;
        document.getElementById('prodMaxInput').value = 220;
    }
    var consensus = (m === 'CONSENSUS');
    document.getElementById('numPairsLabel').textContent = consensus ? 'Amplicons' : 'Primer Pairs';
    document.getElementById('prodMinInput').disabled = consensus;
    document.getElementById('prodMaxInput').disabled = consensus;
    var hint = document.getElementById('designModeHint');
    if (hint) {
        hint.textContent = consensus
            ? 'VHIRPrimerLab: multi-sequence alignment, then conserved-site consensus primers tiled in two pools. Amplicons = number of amplicons; product length is derived from genome length. Prod Min/Max are unused. "Load TMV Example" loads 4 complete TMV genomes.'
            : '';
    }
}

// ── Submit Design ──
async function submitDesign() {
    var btn = document.getElementById('designBtn');
    var status = document.getElementById('designStatusArea');
    var mode = document.getElementById('designModeSelect').value;
    var speciesName = document.getElementById('speciesNameInput').value.trim();
    var numPairs = document.getElementById('numPairsInput').value;
    var prodMin = document.getElementById('prodMinInput').value;
    var prodMax = document.getElementById('prodMaxInput').value;

    var form = new FormData();
    form.append('species_name', speciesName);
    form.append('mode', mode);
    form.append('num_pairs', numPairs);
    form.append('prod_min', prodMin);
    form.append('prod_max', prodMax);

    // Determine input source
    var pasteSeq = document.getElementById('pasteSeqInput').value.trim();
    var fileInput = document.getElementById('fastaFileInput');
    var file = fileInput.files[0];

    if (pasteSeq) {
        // Paste mode: wrap as FASTA if needed
        if (!pasteSeq.startsWith('>')) {
            pasteSeq = '>seq1' + "\n" + pasteSeq.replace(/\s+/g, "\n").replace(/(.{60})/g, "$1\n");
        }
        var blob = new Blob([pasteSeq], {type: 'text/plain'});
        form.append('fasta', blob, 'pasted.fasta');
    } else if (file) {
        form.append('fasta', file);
    } else {
        status.style.display = 'block';
        status.innerHTML = '<div class="alert alert-warning">\u8bf7\u4e0a\u4f20FASTA\u6587\u4ef6\u6216\u7c98\u8d34\u5e8f\u5217\u3002</div>';
        return;
    }

    btn.disabled = true;
    btn.innerHTML = '<span class="spinner-border spinner-border-sm"></span> \u63d0\u4ea4\u4e2d...';
    status.style.display = 'block';
    status.innerHTML = '<div class="alert alert-info"><div class="spinner-border spinner-border-sm"></div> \u6b63\u5728\u63d0\u4ea4\u8bbe\u8ba1\u4efb\u52a1...</div>';

    try {
        var resp = await fetch('/api/design/upload', {method: 'POST', body: form});
        var data = await resp.json();
        if (data.error) {
            status.innerHTML = '<div class="alert alert-danger">' + data.error + '</div>';
            btn.disabled = false;
            btn.innerHTML = '<i class="bi-rocket-takeoff"></i> \u5f00\u59cb\u8bbe\u8ba1';
        } else {
            status.innerHTML = '<div class="alert alert-info"><div class="spinner-border spinner-border-sm"></div> \u4efb\u52a1 <code>' + data.job_id + '</code> \u5df2\u63d0\u4ea4\uff0c\u6b63\u5728\u8bbe\u8ba1\u4e2d...</div>';
            startPolling(data.job_id, speciesName || 'custom_input', mode);
        }
    } catch(err) {
        status.innerHTML = '<div class="alert alert-danger">\u7f51\u7edc\u9519\u8bef: ' + err.message + '</div>';
        btn.disabled = false;
        btn.innerHTML = '<i class="bi-rocket-takeoff"></i> \u5f00\u59cb\u8bbe\u8ba1';
    }
}

// ── Poll ──
function startPolling(jobId, speciesName, designMode) {
    var status = document.getElementById('designStatusArea');
    var results = document.getElementById('designResultsArea');
    var iv = setInterval(async function() {
        try {
            var r = await fetch('/api/design/status/' + jobId);
            var d = await r.json();
            if (d.status === 'completed') {
                clearInterval(iv);
                _lastJobId = jobId;
                try {
                    var rr = await fetch('/api/design/results/' + jobId + '?format=json');
                    var res = await rr.json();
                    if (res.error) {
                        status.innerHTML = '<div class="alert alert-danger">' + res.error + '</div>';
                    } else {
                        var _mode = String(designMode || d.design_mode || '').toUpperCase();
                        var _label = (_mode === 'LAMP')
                            ? ('<strong>' + (res.length || 0) + '</strong> \u5957 LAMP \u5f15\u7269\u7ec4')
                            : (_mode === 'CONSENSUS')
                            ? ('<strong>' + (res.length || 0) + '</strong> \u6761\u6269\u589e\u5b50\uff08\u53cc pool \u5e73\u94fa\uff09')
                            : ('<strong>' + (res.length || 0) + '</strong> \u5bf9\u5f15\u7269');
                        status.innerHTML = '<div class="alert alert-success"><i class="bi-check-circle"></i> \u8bbe\u8ba1\u5b8c\u6210! ' + _label + '</div>';
                        if (_mode === 'LAMP') {
                            results.innerHTML = buildLampDesignResults(res, speciesName || d.species_name);
                        } else {
                            results.innerHTML = buildResultsTable(res, speciesName || d.species_name, designMode || d.design_mode);
                            if (jobId) { try { loadCdsAnnot(jobId, res); } catch (e) {} }
                        }
                    }
                } catch(e2) {
                    status.innerHTML = '<div class="alert alert-warning">\u8bbe\u8ba1\u5b8c\u6210\u4f46\u83b7\u53d6\u7ed3\u679c\u5931\u8d25: ' + e2.message + '</div>';
                }
                var btn = document.getElementById('designBtn');
                btn.disabled = false;
                btn.innerHTML = '<i class="bi-rocket-takeoff"></i> \u5f00\u59cb\u8bbe\u8ba1';
            } else if (d.status === 'failed') {
                clearInterval(iv);
                status.innerHTML = '<div class="alert alert-danger"><i class="bi-exclamation-triangle"></i> \u8bbe\u8ba1\u5931\u8d25: ' + (d.error || '\u672a\u77e5\u9519\u8bef') + '</div>';
                var btn = document.getElementById('designBtn');
                btn.disabled = false;
                btn.innerHTML = '<i class="bi-rocket-takeoff"></i> \u5f00\u59cb\u8bbe\u8ba1';
            } else {
                status.innerHTML = '<div class="alert alert-info"><div class="spinner-border spinner-border-sm"></div> ' + (d.progress_msg || '\u8bbe\u8ba1\u4e2d...') + ' (' + (d.progress_pct || 0) + '%)</div>';
            }
        } catch(e) { clearInterval(iv); }
    }, 3000);
}

// ── 基因组位置图（含 GenBank CDS 轨道）────────────────────────────────────
// results: 设计结果数组；cds: null 或 /api/cds/<acc> 响应 {length, cds:[{start,end,strand,gene,product}]}
function cdsHit(pos, feats) {
    if (!feats || !feats.length) return null;
    for (var k = 0; k < feats.length; k++) {
        var f = feats[k];
        if (pos >= f.start && pos <= f.end) {
            return (f.gene || (f.product || 'CDS').slice(0, 14) || ('CDS' + (k + 1)));
        }
    }
    return null;
}

function buildGenomeViz(results, cds) {
    var hasPositions = false;
    for (var i = 0; i < results.length; i++) {
        if ((parseInt(results[i].Fwd_Start) || 0) > 0 && (parseInt(results[i].Rev_Start) || 0) > 0) { hasPositions = true; break; }
    }
    if (!hasPositions) return '';
    var maxPos = 0;
    for (var i = 0; i < results.length; i++) {
        var rs = parseInt(results[i].Rev_Start) || 0;
        if (rs > maxPos) maxPos = rs;
    }
    var feats = (cds && cds.cds) || [];
    var L = (cds && cds.length > maxPos) ? cds.length : Math.max(maxPos + 200, 500);
    var cdsOff = feats.length ? 36 : 0;              // 顶部 CDS 轨道高度
    var svgW = 780, padL = 55, padR = 60, barW = svgW - padL - padR;
    var svgH = 22 * results.length + 40 + cdsOff;
    var colors = ['#e03131','#1971c2','#2b8a3e','#e8590c','#862e9c','#c92a2a','#1864ab','#2f9e44','#d9480f','#9c36b5'];
    var s = '<svg width="100%" viewBox="0 0 ' + svgW + ' ' + svgH + '" style="max-width:820px;font-family:Consolas,monospace;font-size:11px">';
    // CDS 轨道（正链上格、负链下格；title 悬停看全名与坐标）
    if (feats.length) {
        var cy1 = 8, cy2 = 21;
        s += '<text x="2" y="' + (cy1 + 8) + '" font-size="9" fill="#868e96">CDS</text>';
        for (var k = 0; k < feats.length; k++) {
            var f = feats[k];
            var x1 = padL + (f.start - 1) / L * barW;
            var ww = Math.max((f.end - f.start + 1) / L * barW, 2);
            var cy = f.strand >= 0 ? cy1 : cy2;
            var label = f.gene || (f.product || '').slice(0, 14) || ('CDS' + (k + 1));
            var tip = (f.gene ? f.gene + ' · ' : '') + (f.product || '') + ' — ' + f.start + '..' + f.end + (f.strand < 0 ? ' (complement)' : '');
            s += '<rect x="' + x1.toFixed(1) + '" y="' + cy + '" width="' + ww.toFixed(1) + '" height="10" fill="' + (f.strand >= 0 ? '#74c0fc' : '#b197fc') + '" opacity="0.75" rx="2"><title>' + tip + '</title></rect>';
            if (ww > 30) s += '<text x="' + (x1 + 2) + '" y="' + (cy + 8) + '" font-size="8.5" fill="#1a3d5c">' + label.slice(0, 12) + '</text>';
        }
    }
    // 主轴
    var axisY = svgH - 16;
    s += '<rect x="' + padL + '" y="' + axisY + '" width="' + barW + '" height="6" rx="3" fill="#dee2e6" stroke="#adb5bd" stroke-width="1"/>';
    for (var t = 0; t <= 1; t += 0.25) {
        var tx = padL + t * barW;
        s += '<line x1="' + tx + '" y1="' + (axisY - 4) + '" x2="' + tx + '" y2="' + (axisY + 10) + '" stroke="#868e96" stroke-width="1"/>';
        s += '<text x="' + tx + '" y="' + (axisY + 22) + '" text-anchor="middle" fill="#495057">' + Math.round(t * L).toLocaleString() + '</text>';
    }
    // 引物行
    for (var i = 0; i < results.length; i++) {
        var r = results[i];
        var fs = parseInt(r.Fwd_Start) || 0;
        var rs = parseInt(r.Rev_Start) || 0;
        if (fs <= 0 || rs <= 0) continue;
        var fLen = (r.Fwd_Seq || '').length || 20;
        var rLen = (r.Rev_Seq || '').length || 20;
        var col = colors[i % colors.length];
        var y = cdsOff + 4 + i * 22;
        var fLeft = padL + (fs / L) * barW;
        var fW = Math.max((fLen / L) * barW, 3);
        var rLeft = padL + (rs / L) * barW;
        var rW = Math.max((rLen / L) * barW, 3);
        var ampLeft = fLeft + fW;
        var ampW = rLeft - ampLeft;
        if (ampW > 0) {
            s += '<rect x="' + ampLeft.toFixed(1) + '" y="' + (y + 5) + '" width="' + ampW.toFixed(1) + '" height="3" fill="' + col + '" opacity="0.3" rx="1"/>';
        }
        s += '<rect x="' + fLeft.toFixed(1) + '" y="' + y + '" width="' + fW.toFixed(1) + '" height="8" fill="' + col + '" opacity="0.85" rx="2"><title>F' + (i + 1) + ' @ ' + fs + (feats.length ? (' · ' + (cdsHit(fs, feats) || 'intergenic')) : '') + '</title></rect>';
        s += '<text x="' + Math.max(fLeft - 2, padL - 50) + '" y="' + (y + 7) + '" text-anchor="end" fill="' + col + '" font-weight="bold">F' + (i + 1) + '</text>';
        s += '<rect x="' + rLeft.toFixed(1) + '" y="' + y + '" width="' + rW.toFixed(1) + '" height="8" fill="' + col + '" opacity="0.55" rx="2"><title>R' + (i + 1) + ' @ ' + rs + (feats.length ? (' · ' + (cdsHit(rs, feats) || 'intergenic')) : '') + '</title></rect>';
        s += '<text x="' + (rLeft + rW + 3) + '" y="' + (y + 7) + '" fill="' + col + '" font-size="9">' + fs + '..' + (rs + rLen) + '</text>';
    }
    s += '</svg>';
    return s;
}

// ── 异步补 CDS：拿 job 的 accession → GenBank CDS → 重画图 + 落点汇总 ──
async function loadCdsAnnot(jobId, results) {
    try {
        var mr = await fetch('/api/design/job-meta/' + encodeURIComponent(jobId));
        if (!mr.ok) return;
        var meta = await mr.json();
        if (!meta || !meta.accession) return;
        var cr = await fetch('/api/cds/' + encodeURIComponent(meta.accession));
        if (!cr.ok) return;
        var cds = await cr.json();
        if (!cds || !cds.cds || !cds.cds.length) return;
        var box = document.getElementById('genome-viz-box');
        if (box) {
            var titleEl = box.querySelector('strong');
            if (titleEl) titleEl.innerHTML = '<i class="bi-diagram-3"></i> 引物结合位置'
                + ' <span class="text-muted" style="font-weight:400;font-size:12px">(reference '
                + meta.accession + ' · ' + (cds.length || 0).toLocaleString() + ' bp · '
                + cds.cds.length + ' CDS)</span>';
            var svg = document.getElementById('genome-viz-svg');
            if (svg) svg.innerHTML = buildGenomeViz(results, cds);
        }
        // 落点汇总
        var feats = cds.cds;
        var rows = [];
        for (var i = 0; i < results.length; i++) {
            var r = results[i];
            var fs = parseInt(r.Fwd_Start) || 0, rs = parseInt(r.Rev_Start) || 0;
            if (!fs || !rs) continue;
            var fh = cdsHit(fs, feats) || 'intergenic';
            var rh = cdsHit(rs, feats) || 'intergenic';
            rows.push('F' + (i + 1) + ':' + fh + ' / R' + (i + 1) + ':' + rh);
        }
        if (rows.length && box) {
            box.insertAdjacentHTML('beforeend',
                '<div style="font-size:12px;color:#495057;margin-top:4px"><i class="bi-crosshair"></i> 引物落点：'
                + rows.join(' · ') + '</div>');
        }
    } catch (e) { /* CDS 注释失败不影响主图 */ }
}

// ── Build Results Table ──
function buildResultsTable(results, speciesName, designMode) {
    if (!results || results.length === 0) {
        return '<div class="alert alert-warning">\u672a\u8bbe\u8ba1\u51fa\u5f15\u7269\uff0c\u8bf7\u5c1d\u8bd5\u8c03\u6574\u53c2\u6570\u6216\u4f7f\u7528\u5176\u4ed6\u5e8f\u5217\u3002</div>';
    }

    // ── SVG 引物结合位置图：先画无注释版，再由 loadCdsAnnot 异步补 CDS 轨道与落点 ──
    var genomeViz = '<div id="genome-viz-box" class="mt-2 mb-3 p-2 bg-light rounded">'
        + '<strong><i class="bi-diagram-3"></i> 引物结合位置</strong>'
        + '<div id="genome-viz-svg">' + buildGenomeViz(results, null) + '</div></div>';

    // ── \u8868\u683c ──
    var consensus = String(designMode || '').toUpperCase() === 'CONSENSUS';
    var h = '<div class="card mt-3"><div class="card-header"><strong><i class="bi-clipboard-check"></i> \u8bbe\u8ba1\u7ed3\u679c</strong>';
    h += ' <span class="badge bg-primary">' + (designMode || '') + '</span>';
    h += ' <small class="text-muted ms-2">' + (speciesName || '') + '</small>';
    h += ' <span class="float-end">';
    h += '<button class="btn btn-sm btn-outline-info me-1" onclick="downloadResults(\'json\')">JSON</button>';
    h += '<button class="btn btn-sm btn-outline-success me-1" onclick="downloadResults(\'tsv\')">TSV</button>';
    h += '<button class="btn btn-sm btn-outline-primary" onclick="downloadResults(\'fasta\')">FASTA</button>';
    h += '</span></div><div class="card-body">';
    h += genomeViz;
    h += '<div class="table-responsive"><table class="table table-hover table-sm">';
    h += '<thead class="table-dark"><tr><th>#</th><th>\u6b63\u5411\u5f15\u7269 (5\'→3\')</th><th>Tm</th><th>GC%</th><th>\u53cd\u5411\u5f15\u7269 (5\'→3\')</th><th>Tm</th><th>GC%</th><th>\u4ea7\u7269</th>'
        + (consensus ? '<th>\u8986\u76d6</th>' : '')
        + '<th>\u65b9\u6cd5</th><th>\u8bc4\u5206</th></tr></thead><tbody>';
    for (var i = 0; i < results.length; i++) {
        var r = results[i];
        var fwd = r.Fwd_Seq || '';
        var rev = r.Rev_Seq || '';
        var prodVal = parseInt(r.Product) || 0;
        var prod = prodVal > 0 ? (prodVal + ' bp') : '\u2014';
        var tmF = isFinite(parseFloat(r.Fwd_Tm)) ? parseFloat(r.Fwd_Tm).toFixed(1) : '\u2014';
        var tmR = isFinite(parseFloat(r.Rev_Tm)) ? parseFloat(r.Rev_Tm).toFixed(1) : '\u2014';
        var gcF = isFinite(parseFloat(r.GC_Fwd)) ? parseFloat(r.GC_Fwd).toFixed(1) + '%' : '\u2014';
        var gcR = isFinite(parseFloat(r.GC_Rev)) ? parseFloat(r.GC_Rev).toFixed(1) + '%' : '\u2014';
        var method = r.Method || '\u2014';
        var penalty = r.Penalty != null ? r.Penalty : '\u2014';
        var coverage = isFinite(parseFloat(r.Coverage_Pct)) ? parseFloat(r.Coverage_Pct).toFixed(1) + '%' : '\u2014';
        var probe = r.Probe_Seq || '';
        h += '<tr><td>' + (i + 1) + '</td>';
        h += '<td><span class="primer-seq">' + fwd + '</span></td>';
        h += '<td>' + tmF + '</td><td>' + gcF + '</td>';
        h += '<td><span class="primer-seq">' + rev + '</span></td>';
        h += '<td>' + tmR + '</td><td>' + gcR + '</td>';
        h += '<td>' + prod + '</td>';
        if (consensus) h += '<td>' + coverage + '</td>';
        h += '<td>' + method + '</td>';
        h += '<td>' + penalty + '</td></tr>';
        if (probe) {
            h += '<tr><td></td><td colspan="' + (consensus ? 10 : 9) + '"><span class="probe-seq">\u63a2\u9488: ' + probe + '</span></td></tr>';
        }
    }
    h += '</tbody></table></div></div></div>';
    return h;
}

// ── LAMP 结果卡片（uni-shine 风格）──
function buildLampDesignResults(results, speciesName) {
    if (!results || !results.length) {
        return '<div class="alert alert-warning">未设计出 LAMP 套，请调整序列/参数。</div>';
    }
    var colors = {
        f3: ['#fdecea', '#e53935'], f2: ['#fff3e0', '#fb8c00'],
        f1: ['#fffde7', '#fbc02d'], lf: ['#f3e5f5', '#8e24aa'],
        b1: ['#e8f5e9', '#43a047'], lb: ['#e8f5e9', '#2e7d32'],
        b2: ['#e8f5e9', '#1b5e20'], b3: ['#e3f2fd', '#1e88e5']
    };
    var h = '<div class="card mt-3"><div class="card-header">'
        + '<strong>LAMP 六引物组设计结果</strong> '
        + '<span class="badge bg-success">LAMP</span> '
        + '<small class="text-muted ms-2">' + esc(speciesName || '') + '</small>'
        + '<span class="float-end">'
        + '<button class="btn btn-sm btn-outline-info me-1" onclick="downloadResults(\'json\')">JSON</button>'
        + '<button class="btn btn-sm btn-outline-success me-1" onclick="downloadResults(\'tsv\')">TSV</button>'
        + '<button class="btn btn-sm btn-outline-primary" onclick="downloadResults(\'fasta\')">FASTA</button>'
        + '</span></div><div class="card-body"><div class="row g-3">';
    results.forEach(function (r, i) {
        var score = parseFloat(r.Score || 0);
        var s10 = (score / 10).toFixed(2);
        var pen = (100 - score).toFixed(2);
        var chips = (r.Primers || []).map(function (p) {
            var c = colors[p.role] || ['#eee', '#999'];
            return '<span style="display:inline-flex;flex-direction:column;'
                + 'padding:4px 8px;border-radius:6px;margin:0 5px 5px 0;'
                + 'font-size:11.5px;line-height:1.3;min-width:70px;'
                + 'background:' + c[0] + ';border:1px solid ' + c[1] + '">'
                + '<b>' + esc(p.label) + '</b>'
                + '<span style="color:#495057;font-size:10.5px">' + p.len
                + 'nt · ' + (+p.tm).toFixed(1) + '°C</span></span>';
        }).join('');
        var rows = (r.Primers || []).map(function (p) {
            return '<tr><td><b>' + esc(p.label) + '</b></td><td>' + p.pos
                + '</td><td>' + p.len + '</td><td>' + (+p.tm).toFixed(2)
                + '</td><td>' + (+p.gc).toFixed(1) + '</td><td>'
                + (+p.dg).toFixed(2) + '</td>'
                + '<td style="font-family:Consolas,monospace">' + esc(p.seq)
                + '</td></tr>';
        }).join('');
        h += '<div class="col-md-6"><div class="card h-100" style="border-radius:12px">'
            + '<div class="card-body">'
            + '<div class="d-flex align-items-start gap-3">'
            + '<div style="width:44px;height:44px;border-radius:10px;background:#0b7285;'
            + 'color:#fff;font-weight:700;display:flex;align-items:center;'
            + 'justify-content:center;font-size:18px;flex:none">' + (i + 1) + '</div>'
            + '<div><div style="font-size:15px"><b>Score ' + s10 + '</b> '
            + '<span class="text-muted">penalty ' + pen + '</span>'
            + (r.Warnings ? ' <span class="text-danger">⚠ ' + r.Warnings + '</span>' : '')
            + '</div><div class="text-muted" style="font-size:12px">'
            + (r.Product || 0) + ' bp · ' + esc(r.Set_ID || '') + '</div></div></div>'
            + '<div class="mt-2">' + chips + '</div>'
            + '<div class="row g-2 mt-1"><div class="col-6">'
            + '<div style="background:#fff9db;border:1px solid #ffe066;border-radius:6px;padding:6px 8px;font-size:12px">FIP <code>'
            + esc((r.FIP || '').slice(0, 26)) + '</code></div></div><div class="col-6">'
            + '<div style="background:#e7f5ff;border:1px solid #a5d8ff;border-radius:6px;padding:6px 8px;font-size:12px">BIP <code>'
            + esc((r.BIP || '').slice(0, 26)) + '</code></div></div></div>'
            + '<details class="mt-2"><summary style="cursor:pointer">引物明细</summary>'
            + '<div class="table-responsive"><table class="table table-sm" style="font-size:12px">'
            + '<thead><tr><th>Primer</th><th>Pos</th><th>Len</th><th>Tm</th>'
            + '<th>GC%</th><th>3\'DG</th><th>Sequence</th></tr></thead><tbody>'
            + rows + '</tbody></table></div></details>'
            + '</div></div></div>';
    });
    h += '</div></div></div>';
    return h;
}

// ── \u4e0b\u8f7d ──
function downloadResults(fmt) {
    if (_lastJobId) window.open('/api/design/results/' + _lastJobId + '?format=' + fmt, '_blank');
}

// ── Auto-load job from URL param ──
(function() {
    var params = new URLSearchParams(window.location.search);
    var jid = params.get('job_id');
    if (jid) {
        var status = document.getElementById('designStatusArea');
        status.style.display = 'block';
        status.innerHTML = '<div class="alert alert-info"><div class="spinner-border spinner-border-sm"></div> \u52a0\u8f7d\u4efb\u52a1 <code>' + jid + '</code>...</div>';
        startPolling(jid, '', '');
    }
})();
</script>
{% endblock %}''')




# ======================================================================

def get_db():
    """获取数据库连接"""
    if 'db' not in g:
        g.db = sqlite3.connect(str(DB_PATH))
        g.db.row_factory = sqlite3.Row
        g.db.executescript('PRAGMA journal_mode=WAL; PRAGMA busy_timeout=5000; PRAGMA synchronous=NORMAL;')
    return g.db


def close_db(e=None):
    """关闭数据库连接"""
    db = g.pop('db', None)
    if db is not None:
        db.close()


# ── 首页统计 TTL 缓存 ──────────────────────────────────────────────
# 首页统计 (全表 COUNT / GROUP BY / 各类型 TOP5) 在数据库不变时是静态数据。
# 旧实现每个请求都重扫 primers(8万+)/validation 全表并逐行计数，实测 TTFB 2.46s;
# 这里用 1h 的进程内 TTL 缓存, 命中时首页只剩一次模板渲染。
HOME_STATS_TTL = 3600  # 秒；数据月更，首页统计无需每 5 分钟重算一次

_home_stats_cache = {'ts': 0.0, 'data': None}
_home_stats_lock = threading.Lock()


def _resolve_species(c, name):
    """NCBI 同义名 -> ICTV 规范名（species_alias 表；无表/无命中原样返回）。"""
    if not name:
        return name
    try:
        c.execute('SELECT canonical_name FROM species_alias '
                  'WHERE alias_name = ?', (name,))
        row = c.fetchone()
        if row:
            return row['canonical_name'] if hasattr(row, 'keys') else row[0]
    except sqlite3.OperationalError:
        pass
    return name


_LAMP_ROLE_META = [
    ('f3', 'F3', '#fdecea', '#e53935'),
    ('f2', 'F2', '#fff3e0', '#fb8c00'),
    ('f1', 'F1c', '#fffde7', '#fbc02d'),
    ('lf', 'Floop', '#f3e5f5', '#8e24aa'),
    ('b1', 'B1c', '#e8f5e9', '#43a047'),
    ('lb', 'Bloop', '#e8f5e9', '#2e7d32'),
    ('b2', 'B2', '#e8f5e9', '#1b5e20'),
    ('b3', 'B3', '#e3f2fd', '#1e88e5'),
]


def _lamp_set_view(s):
    """给一套 LAMP 补卡片/详情页派生字段（score10/penalty/warn/chips）。"""
    d = dict(s)
    try:
        score = float(d.get('score') or 0)
    except (TypeError, ValueError):
        score = 0.0
    d['score10'] = round(score / 10.0, 2)
    d['penalty'] = round(max(0.0, 100.0 - score), 2)
    notes = [n for n in (d.get('notes') or '').split(';') if n.strip()]
    warn = len(notes)
    try:
        if float(d.get('max_cross_pct') or 0) >= 70:
            warn += 1
        if float(d.get('max_self_pct') or 0) >= 70:
            warn += 1
        if float(d.get('cov_min') or 0) < 0.8:
            warn += 1
    except (TypeError, ValueError):
        pass
    d['warn_count'] = warn
    chips = []
    for role, label, bg, bd in _LAMP_ROLE_META:
        seq = (d.get(role + '_seq') or '').strip()
        if not seq:
            continue
        chips.append({
            'key': role, 'label': label, 'seq': seq, 'len': len(seq),
            'tm': d.get(role + '_tm') or 0,
            'pos': d.get(role + '_pos') or 0,
            'dg': d.get(role + '_dg') or 0,
            'gc': d.get(role + '_gc') or 0,
            'cov': d.get(role + '_cov'),
            'bg': bg, 'bd': bd,
        })
    d['chips'] = chips
    fip = d.get('fip_seq') or ''
    bip = d.get('bip_seq') or ''
    d['fip_short'] = fip[:26] + ('…' if len(fip) > 26 else '')
    d['bip_short'] = bip[:26] + ('…' if len(bip) > 26 else '')
    return d


def _lamp_seq_view(s):
    """把 context_seq 切成 80bp 双链块，并按引物结合区着色。

    返回 (blocks, legend)。blocks[i] = {start, end, target, comp, coords}，
    target/comp 已是带 <span style=background> 的 HTML。
    """
    seq = (s.get('context_seq') or '').upper()
    if not seq:
        return [], []
    try:
        base = int(s.get('context_start') or 1)
    except (TypeError, ValueError):
        base = 1
    spans = []
    for role, label, bg, bd in _LAMP_ROLE_META:
        try:
            pos = int(s.get(role + '_pos') or 0)
        except (TypeError, ValueError):
            pos = 0
        pseq = (s.get(role + '_seq') or '').strip()
        if pos > 0 and pseq:
            a = pos - base
            spans.append((a, a + len(pseq), bg, label,
                          s.get(role + '_tm') or 0))
    comp_all = seq.translate(str.maketrans('ACGT', 'TGCA'))[::-1]

    def paint(text, coords):
        out, i = [], 0
        while i < len(text):
            hit = None
            for a, b, bg, label in coords:
                if a <= i < b:
                    hit = (a, b, bg, label)
                    break
            if hit:
                a, b, bg, label = hit
                j = min(len(text), b)
                out.append('<span class="lamp-hl" style="background:%s" '
                           'title="%s">%s</span>'
                           % (bg, label, text[i:j]))
                i = j
            else:
                nxt = min([a for a, b, bg, label in coords if a > i],
                          default=len(text))
                out.append(text[i:nxt])
                i = nxt
        return ''.join(out)

    blocks = []
    for b0 in range(0, len(seq), 80):
        seg = seq[b0:b0 + 80]
        cseg = comp_all[b0:b0 + 80]
        tcoords, ccoords = [], []
        for a, b, bg, label, _tm in spans:
            if b <= b0 or a >= b0 + len(seg):
                continue
            aa, bb = max(0, a - b0), min(len(seg), b - b0)
            tcoords.append((aa, bb, bg, label))
            ccoords.append((len(seg) - bb, len(seg) - aa, bg, label))
        coords = ''.join('<span>%d</span>' % (base + b0 + k)
                         for k in range(0, len(seg), 10))
        blocks.append({
            'start': base + b0,
            'end': base + b0 + len(seg) - 1,
            'target': paint(seg, tcoords),
            'comp': paint(cseg, ccoords),
            'coords': coords,
        })
    legend = [{'label': label, 'tm': tm, 'bg': bg}
              for _a, _b, bg, label, tm in spans]
    return blocks, legend


def _compute_home_stats():
    """全量计算首页统计 (仅在缓存失效时调用)。"""
    db = sqlite3.connect(str(DB_PATH))
    try:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA busy_timeout=5000')
        c = db.cursor()

        species_count = c.execute('SELECT COUNT(*) FROM taxonomy').fetchone()[0]
        primer_count = c.execute('SELECT COUNT(*) FROM primers').fetchone()[0]
        recommended_count = c.execute(
            "SELECT COUNT(*) FROM validation WHERE recommendation IN ('RECOMMENDED','PASS')"
        ).fetchone()[0]
        families_count = c.execute(
            "SELECT COUNT(DISTINCT family) FROM taxonomy "
            "WHERE family NOT IN ('', 'None')"
        ).fetchone()[0]

        # 类型分布: SQL 聚合 (原来是取回 8 万行后在 Jinja 里逐行计时)
        type_counts = {t: 0 for t in ('PCR', 'qPCR', 'DEGENERATE', 'TILED',
                                      'LAMP')}
        for row in c.execute(
            'SELECT primer_type, COUNT(*) AS n FROM primers GROUP BY primer_type'
        ):
            type_counts[row['primer_type']] = row['n']

        # LAMP（2026-11-24；表不存在时按 0 处理）
        lamp_count = lamp_species = 0
        try:
            row = c.execute('SELECT COUNT(*), COUNT(DISTINCT species_name) '
                            'FROM lamp_primers').fetchone()
            lamp_count, lamp_species = row[0], row[1]
            type_counts['LAMP'] = lamp_count
        except sqlite3.OperationalError:
            pass

        # 类型×物种数分布（首页分布图 Species 视图）：每种 primer_type 的去重物种数
        type_species_counts = {t: 0 for t in ('PCR', 'qPCR', 'DEGENERATE',
                                              'TILED', 'LAMP')}
        for row in c.execute(
            'SELECT primer_type, COUNT(DISTINCT species_name) AS n '
            'FROM primers GROUP BY primer_type'
        ):
            type_species_counts[row['primer_type']] = row['n']
        type_species_counts['LAMP'] = lamp_species

        # NCBI 名总数（6,783；站点按 ICTV 规范名 + NCBI 同义名两种口径展示）
        ncbi_species_count = 0
        try:
            ncbi_species_count = c.execute(
                'SELECT COUNT(*) FROM species_alias').fetchone()[0]
        except sqlite3.OperationalError:
            pass

        # 每种类型的 TOP5 物种
        top_by_type = {}
        for ptype in ('PCR', 'qPCR', 'DEGENERATE', 'TILED'):
            rows = c.execute('''
                SELECT t.species_name, COUNT(p.primer_id) as cnt,
                       ROUND(AVG(v.overall_score),1) as avg_score,
                       MAX(t.genome_length) as glen
                FROM primers p
                JOIN taxonomy t ON p.species_name = t.species_name
                JOIN validation v ON p.primer_id = v.primer_id
                WHERE p.primer_type = ?
                GROUP BY t.species_name
                ORDER BY avg_score DESC LIMIT 5
            ''', (ptype,)).fetchall()
            top_by_type[ptype] = [dict(r) for r in rows]

        # LAMP Top 物种（按最高套评分）
        try:
            rows = c.execute('''
                SELECT species_name, COUNT(*) AS cnt,
                       ROUND(MAX(score), 1) AS avg_score
                FROM lamp_primers
                GROUP BY species_name
                ORDER BY avg_score DESC LIMIT 5
            ''').fetchall()
            top_by_type['LAMP'] = [dict(r) for r in rows]
        except sqlite3.OperationalError:
            top_by_type['LAMP'] = []

        # Top families（按物种数）——首页右侧填充/导航
        top_families = []
        try:
            rows = c.execute(
                "SELECT family, COUNT(*) AS n FROM taxonomy "
                "WHERE family NOT IN ('', 'None') "
                "GROUP BY family ORDER BY n DESC LIMIT 10").fetchall()
            top_families = [dict(r) for r in rows]
        except sqlite3.OperationalError:
            pass

        return {
            'species_count': species_count,
            'primer_count': primer_count,
            'recommended_count': recommended_count,
            'families_count': families_count,
            'type_counts': type_counts,
            'type_species_counts': type_species_counts,
            'top_by_type': top_by_type,
            'top_families': top_families,
            'max_family': max([f['n'] for f in top_families], default=1),
            'lamp_count': lamp_count or 0,
            'lamp_species': lamp_species or 0,
            'ncbi_species_count': ncbi_species_count or 0,
        }
    finally:
        db.close()


def _get_home_stats():
    """返回首页统计 (300s TTL 缓存, 线程安全)。"""
    data = _home_stats_cache['data']
    if data is not None and time.monotonic() - _home_stats_cache['ts'] < HOME_STATS_TTL:
        return data
    with _home_stats_lock:
        # 双重检查: 等锁期间可能已被其他线程刷新
        data = _home_stats_cache['data']
        now = time.monotonic()
        if data is not None and now - _home_stats_cache['ts'] < HOME_STATS_TTL:
            return data
        data = _compute_home_stats()
        _home_stats_cache['data'] = data
        _home_stats_cache['ts'] = time.monotonic()
        return data


def _dimer_viz_html(seq, label, max_len=12):
    """生成引物二聚体碱基配对可视化 HTML"""
    from Bio.Seq import Seq
    rc = str(Seq(seq).reverse_complement())
    best_len, best_start, best_rc = 0, 0, 0
    for i in range(len(seq)):
        for j in range(i + 3, min(i + max_len + 1, len(seq) + 1)):
            if seq[i:j] in rc:
                if j - i > best_len:
                    best_len = j - i; best_start = i; best_rc = rc.find(seq[i:j])
    if best_len < 3: return ''
    s = seq; r = rc
    conn = [' '] * len(s)
    for k in range(best_len): conn[best_start + k] = '|'
    html = f'<div style="font-family:Consolas,monospace;font-size:11px;line-height:1.3;margin:2px 0;white-space:nowrap;overflow-x:auto">'
    html += f'<b>{label}</b> ({best_len}bp)<br>'
    html += f'5\' <span style="color:#e03131">{s[:best_start]}</span>'
    html += f'<span style="background:#ffe3e3;color:#c92a2a;font-weight:700">{s[best_start:best_start+best_len]}</span>'
    html += f'<span style="color:#e03131">{s[best_start+best_len:]}</span> 3\'<br>'
    html += f'&nbsp;&nbsp;&nbsp;{"".join(conn[:best_start])}<span style="color:#2b8a3e;font-weight:700">{"".join(conn[best_start:best_start+best_len])}</span>{"".join(conn[best_start+best_len:])}<br>'
    html += f'3\' <span style="color:#1971c2">{r[:best_rc]}</span>'
    html += f'<span style="background:#d0ebff;color:#1864ab;font-weight:700">{r[best_rc:best_rc+best_len]}</span>'
    html += f'<span style="color:#1971c2">{r[best_rc+best_len:]}</span> 5\'</div>'
    return html


def create_app():
    """创建 Flask 应用"""
    app = Flask(__name__)
    app.teardown_appcontext(close_db)
    app.config['JSON_AS_ASCII'] = False
    app.jinja_env.globals['_dimer_viz_html'] = _dimer_viz_html

    def _dimer_bp(seq):
        """计算自二聚体最长匹配bp数"""
        from Bio.Seq import Seq
        rc = str(Seq(seq).reverse_complement())
        best = 0
        for i in range(len(seq)):
            for j in range(i + 3, min(i + 13, len(seq) + 1)):
                if seq[i:j] in rc: best = max(best, j - i)
        return best

    def _cross_dimer_bp(fwd, rev):
        """计算Cross-Dimer最长匹配bp数"""
        from Bio.Seq import Seq
        rc_rev = str(Seq(rev).reverse_complement())
        best = 0
        for i in range(len(fwd)):
            for j in range(i + 3, min(i + 13, len(fwd) + 1)):
                if fwd[i:j] in rc_rev: best = max(best, j - i)
        return best

    app.jinja_env.globals['_dimer_bp'] = _dimer_bp
    app.jinja_env.globals['_cross_dimer_bp'] = _cross_dimer_bp

    # ── Primer Design Service ──
    design_mgr = None
    if DESIGN_SERVICE_AVAILABLE:
        from pathlib import Path as _Path
        design_mgr = DesignJobManager(
            jobs_dir=_Path("design_jobs"),
            species_fasta_dir=_Path("split_species/species")
        )
    app.config['design_mgr'] = design_mgr

    # ── 在线引物设计路由 (/api/design/*) ──
    if DESIGN_SERVICE_AVAILABLE:
        try:
            from design_web_routes import register_design_routes
            register_design_routes(app)
            # 设计页此前从未挂载（/design 一直返回 "Design template not loaded"），
            # 实际设计入口只有 /identify/?tab=primer；这里补挂，页面含 CDS 轨道结果图。
            app.config['DESIGN_TEMPLATE'] = DESIGN_TEMPLATE
        except Exception as e:
            app.logger.warning("design routes not registered: %s", e)

    # ── VHIRPrimerLab full app (/vhir + /api/vhir/*) ──
    try:
        from vhir_routes import register_vhir_routes
        register_vhir_routes(app)
    except Exception as e:
        app.logger.warning("vhir routes not registered: %s", e)

    # ── PlantVirusDB controlled agent layer: plan → confirm → run ──
    try:
        from agent_api import register_agent_routes
        register_agent_routes(app)
    except Exception as e:
        app.logger.warning("agent routes not registered: %s", e)

    # ── In-product LLM tool-calling agent (POST /api/agent/chat) ──
    try:
        from agent_chat import register_agent_chat_routes
        register_agent_chat_routes(app)
    except Exception as e:
        app.logger.warning("agent chat route not registered: %s", e)


    # ========== 首页 ==========
    @app.route('/')
    def index():
        # 统计类查询全部走 300s TTL 缓存 (见 _get_home_stats), 避免每个请求重扫全表
        stats = _get_home_stats()

        meta_description = (
            f"Plant virus primer database: {stats['primer_count']:,} unique PCR/qPCR primer pairs "
            f"across {stats['species_count']:,} virus species, with Primer3/varVAMP/Olivar design "
            f"and a REST API."
        )

        return render_template_string(INDEX_TEMPLATE,
            species_count=stats['species_count'],
            primer_count=stats['primer_count'],
            type_counts=stats['type_counts'],
            type_species_counts=stats.get('type_species_counts', {}),
            recommended_count=stats['recommended_count'],
            families_count=stats['families_count'],
            top_by_type=stats['top_by_type'],
            top_families=stats.get('top_families', []),
            max_family=stats.get('max_family', 1),
            lamp_count=stats.get('lamp_count', 0),
            lamp_species=stats.get('lamp_species', 0),
            ncbi_species_count=stats.get('ncbi_species_count', 0),
            meta_description=meta_description,
            canonical_url='http://39.106.101.94/primers/',
            year=datetime.now().year
        )

    # ========== 搜索 ==========
    @app.route('/search')
    def search():
        db = get_db()
        c = db.cursor()

        query = request.args.get('q', '').strip()
        type_filter = request.args.get('type', '').strip()
        method_filter = request.args.get('method', '').strip()
        rec_filter = request.args.get('recommendation', '').strip()
        family_filter = request.args.get('family', '').strip()

        # LAMP 在独立表：搜索页选 LAMP 直接跳 /lamp
        if type_filter.upper() == 'LAMP':
            from urllib.parse import quote
            from flask import redirect
            return redirect('lamp' + ('?q=' + quote(query) if query else ''))

        where = ['1=1']
        params = []

        if query:
            terms = _expand_search_terms(query)
            sp_clauses = ' OR '.join(['p.species_name LIKE ?'] * len(terms))
            params.extend([f'%{t}%' for t in terms])
            _canon = _resolve_species(c, query)
            if _canon and _canon != query:
                sp_clauses += ' OR p.species_name = ?'
                params.append(_canon)
            where.append(f'''({sp_clauses} OR t.genus LIKE ?
                          OR t.family LIKE ? OR p.fwd_sequence LIKE ?
                          OR p.rev_sequence LIKE ?)''')
            like_q = f'%{query}%'
            params.extend([like_q, like_q, like_q, like_q])

        if type_filter:
            where.append('p.primer_type = ?')
            params.append(type_filter)

        if method_filter:
            where.append('p.design_method = ?')
            params.append(method_filter)

        if rec_filter:
            where.append('v.recommendation = ?')
            params.append(rec_filter)

        if family_filter:
            where.append('t.family = ?')
            params.append(family_filter)

        sql = f'''
            SELECT p.primer_id, p.species_name, p.primer_type, p.pair_id,
                   p.fwd_sequence, p.rev_sequence, p.probe_sequence,
                   p.product_size, p.gc_fwd, p.gc_rev,
                   t.genus, t.family, t.priority,
                   v.overall_score, v.recommendation, v.dimer_warning
            FROM primers p
            LEFT JOIN taxonomy t ON p.species_name = t.species_name
            LEFT JOIN validation v ON p.primer_id = v.primer_id
            WHERE {' AND '.join(where)}
            ORDER BY v.overall_score DESC, p.product_size ASC
            LIMIT 200
        '''

        c.execute(sql, params)
        results = [dict(r) for r in c.fetchall()]

        c.execute(f'''
            SELECT COUNT(*) FROM primers p
            LEFT JOIN taxonomy t ON p.species_name = t.species_name
            LEFT JOIN validation v ON p.primer_id = v.primer_id
            WHERE {' AND '.join(where)}
        ''', params)

        try:
            total = c.fetchone()[0]
        except Exception:
            total = len(results)

        return render_template_string(SEARCH_TEMPLATE,
            query=query, type_filter=type_filter, method_filter=method_filter, rec_filter=rec_filter,
            results=results, total=total, year=datetime.now().year
        )

    # ========== Species详情 ==========
    @app.route('/species/<path:species>')
    def species_detail(species):
        from urllib.parse import unquote
        species = unquote(species)
        db = get_db()
        c = db.cursor()
        requested_species = species
        species = _resolve_species(c, species)

        c.execute('SELECT * FROM taxonomy WHERE species_name = ?', (species,))
        tax_row = c.fetchone()
        taxonomy = dict(tax_row) if tax_row else {}

        c.execute('''
            SELECT p.*, v.*
            FROM primers p
            LEFT JOIN validation v ON p.primer_id = v.primer_id
            WHERE p.species_name = ?
            ORDER BY v.overall_score DESC, p.pair_id ASC
        ''', (species,))
        primers_raw = c.fetchall()

        primers = []
        recommended_count = 0
        max_product = 0; max_tile = 0
        for row in primers_raw:
            d = dict(row)
            primers.append(d)
            if d.get('recommendation') in ('RECOMMENDED','PASS'):
                recommended_count += 1
            if (d.get('product_size') or 0) > max_product:
                max_product = d['product_size']
            if (d.get('tile_id') or 0) > max_tile:
                max_tile = d['tile_id']

        # genome长度估计
        est_genome_len = int(taxonomy.get('genome_length', 0) or 0)

        # ── GenBank CDS 注释 + 每对引物的落点（物种详情页 Coverage Map 下方轨道）──
        cds_feats, cds_acc = [], None
        try:
            from design_web_routes import _fetch_cds, _species_to_accession
            cds_acc = _species_to_accession(species)
            if cds_acc:
                cds_data, _err = _fetch_cds(cds_acc)
                cds_feats = (cds_data or {}).get("cds") or []
        except Exception:
            cds_feats, cds_acc = [], None

        def _cds_label(pos):
            for f in cds_feats:
                if f.get("start", 0) <= pos <= f.get("end", 0):
                    return (f.get("gene") or (f.get("product") or "CDS")[:18] or "CDS")
            return ""

        for d in primers:
            fp_v = int(d.get('fwd_position') or 0)
            rp_v = int(d.get('rev_position') or 0)
            if est_genome_len > 0 and fp_v > 0:
                fp_v = fp_v % est_genome_len
            fh = _cds_label(fp_v)
            rh = _cds_label(rp_v)
            if fp_v:
                d['_hit'] = 'F:' + (fh or 'intergenic') + ' / R:' + (rh or 'intergenic')
            else:
                d['_hit'] = ''

        # LAMP 六引物组（2026-11-24；表不存在时为空）
        lamp_sets = []
        try:
            c.execute('SELECT * FROM lamp_primers WHERE species_name = ? '
                      'ORDER BY segment, rank', (species,))
            lamp_sets = [dict(r) for r in c.fetchall()]
        except sqlite3.OperationalError:
            pass

        # 物种名→accession 失败时，用 LAMP 行里记录的代表登录号补 CDS
        if not cds_feats and lamp_sets:
            for _s in lamp_sets:
                _acc = (_s.get('accession') or '').strip()
                if not _acc:
                    continue
                try:
                    from design_web_routes import _fetch_cds
                    _cds_data, _err = _fetch_cds(_acc)
                    cds_feats = (_cds_data or {}).get('cds') or []
                    if cds_feats:
                        cds_acc = _acc
                        break
                except Exception:
                    pass

        # LAMP 位置 + GenBank CDS 区间：算每套的基因组跨度与重叠 CDS
        # （多分离物共识坐标与登录号坐标不一致，只对单分离物标 CDS）
        _roles = ('f3', 'f2', 'f1', 'b1', 'b2', 'b3', 'lf', 'lb')
        for s in lamp_sets:
            starts, ends = [], []
            for _r in _roles:
                try:
                    _p = int(s.get(_r + '_pos') or 0)
                    _l = len(s.get(_r + '_seq') or '')
                except (TypeError, ValueError):
                    _p, _l = 0, 0
                if _p > 0:
                    starts.append(_p)
                    ends.append(_p + max(_l, 1) - 1)
            s['span_start'] = min(starts) if starts else 0
            s['span_end'] = max(ends) if ends else 0
            s['cds_hits'] = []
            try:
                single = int(s.get('n_isolates') or 0) == 1
            except (TypeError, ValueError):
                single = False
            if cds_feats and single and s['span_start']:
                for f in cds_feats:
                    try:
                        fs, fe = int(f.get('start')), int(f.get('end'))
                    except (TypeError, ValueError):
                        continue
                    if not (fe < s['span_start'] or fs > s['span_end']):
                        s['cds_hits'].append(f)

        cds_max = 0
        for f in (cds_feats or []):
            try:
                cds_max = max(cds_max, int(f.get('end') or 0))
            except (TypeError, ValueError):
                pass

        return render_template_string(SPECIES_TEMPLATE,
            species=requested_species, canonical_species=species,
            alias_of=(species if requested_species != species else ''),
            taxonomy=taxonomy,
            primers=primers, recommended_count=recommended_count,
            est_genome_len=est_genome_len,
            cds_feats=cds_feats, cds_acc=cds_acc, cds_max=cds_max,
            lamp_sets=lamp_sets,
            year=datetime.now().year
        )

    # ========== In Silico PCR Amplicons计算 ==========
    BLAST_DIR = Path("designed_primers/blast")
    MAX_EPCR_AMP_LEN = 5000

    def _compute_epcr_amplicons(species, ptype, pair_id):
        """从 BLAST CSV 中提取配对amplicons（方向相向 + 距离 ≤ 5000bp）"""
        amplicons = []
        if not BLAST_DIR.exists():
            return amplicons
        # 匹配文件名: blast_{species}_{type}_{idx}.csv
        safe_sp = species.replace(' ', '_')[:30]
        pattern = f"blast_{safe_sp}_{ptype}_"
        csv_files = sorted(BLAST_DIR.glob(f"{pattern}*.csv"))
        if not csv_files:
            return amplicons

        try:
            # 读取所有匹配的CSV，找到属于此Primer Pairs的命中
            import pandas as _pd
            all_hits = []
            for cf in csv_files:
                df = _pd.read_csv(cf)
                all_hits.append(df)
            if not all_hits:
                return amplicons
            df = _pd.concat(all_hits, ignore_index=True)

            # 分离 FWD/REV
            fwd_hits = df[df['Direction'] == 'FWD']
            rev_hits = df[df['Direction'] == 'REV']

            # 按 Hit_ID 分组
            fwd_by_seq = {}
            for _, h in fwd_hits.iterrows():
                sid = h['Hit_ID']
                fwd_by_seq.setdefault(sid, []).append(h)
            rev_by_seq = {}
            for _, h in rev_hits.iterrows():
                sid = h['Hit_ID']
                rev_by_seq.setdefault(sid, []).append(h)

            # 找配对amplicons
            for sid in set(fwd_by_seq.keys()) & set(rev_by_seq.keys()):
                if sid in {'nan', 'None', ''}: continue
                for _, fh in fwd_by_seq[sid].iterrows():
                    for _, rh in rev_by_seq[sid].iterrows():
                        f_plus = fh['Sstart'] < fh['Send']
                        r_plus = rh['Sstart'] < rh['Send']
                        if f_plus == r_plus:
                            continue  # Same direction → cannot amplify
                        coords = [fh['Sstart'], fh['Send'], rh['Sstart'], rh['Send']]
                        amp_len = max(coords) - min(coords)
                        if amp_len > MAX_EPCR_AMP_LEN:
                            continue
                        is_target = fh.get('Is_Target', False) or rh.get('Is_Target', False)
                        is_plant = fh.get('Is_Plant', False) or rh.get('Is_Plant', False)
                        amplicons.append({
                            'seq_id': str(sid)[:60],
                            'amp_len': int(amp_len),
                            'desc': str(fh.get('Hit_Description', ''))[:80],
                            'is_target': bool(is_target),
                            'is_plant': bool(is_plant)
                        })
        except Exception:
            pass

        # 去重排序
        seen = set()
        uniq = []
        for a in amplicons:
            key = (a['seq_id'], a['amp_len'])
            if key not in seen:
                seen.add(key)
                uniq.append(a)
        uniq.sort(key=lambda x: (not x['is_target'], x['amp_len']))
        return uniq[:50]

    # ========== 引物详情 ==========
    @app.route('/primer/<int:primer_id>')
    def primer_detail(primer_id):
        db = get_db()
        c = db.cursor()

        c.execute('SELECT * FROM primers WHERE primer_id = ?', (primer_id,))
        p_row = c.fetchone()
        if not p_row:
            return "Primer not found", 404

        c.execute('SELECT * FROM validation WHERE primer_id = ?', (primer_id,))
        v_row = c.fetchone()

        p = dict(p_row)
        v = dict(v_row) if v_row else None

        # genome长度
        c.execute('SELECT genome_length FROM taxonomy WHERE species_name = ?',
                  (p.get('species_name', ''),))
        tax_row = c.fetchone()
        genome_len = tax_row['genome_length'] if tax_row else 0

        # In Silico PCR Amplicons
        epcr = _compute_epcr_amplicons(
            p.get('species_name', ''), p.get('primer_type', ''), p.get('pair_id', '')
        )

        # GenBank CDS 区间（引物位置下方展示；2026-11-24）
        primer_cds, cds_acc = [], None
        try:
            from design_web_routes import _fetch_cds, _species_to_accession
            cds_acc = _species_to_accession(p.get('species_name', ''))
            if not cds_acc:
                c.execute("SELECT accession FROM lamp_primers "
                          "WHERE species_name = ? AND accession != '' LIMIT 1",
                          (p.get('species_name', ''),))
                _r = c.fetchone()
                if _r:
                    cds_acc = _r['accession'] if hasattr(_r, 'keys') else _r[0]
            if cds_acc:
                _data, _err = _fetch_cds(cds_acc)
                feats = (_data or {}).get('cds') or []
                a = int(p.get('fwd_position') or 0)
                b = int(p.get('rev_position') or 0)
                if b <= a:
                    b = a + int(p.get('product_size') or 0)
                if a > 0:
                    primer_cds = [
                        f for f in feats
                        if not (int(f.get('end') or 0) < a
                                or int(f.get('start') or 0) > b)
                    ]
        except Exception:
            primer_cds, cds_acc = [], None

        return render_template_string(PRIMER_DETAIL_TEMPLATE,
            p=p, v=v, epcr=epcr, genome_len=genome_len,
            primer_cds=primer_cds, cds_acc=cds_acc,
            year=datetime.now().year
        )

    # ========== 浏览 ==========
    @app.route('/browse')
    def browse():
        db = get_db()
        c = db.cursor()

        c.execute('''
            SELECT t.species_name, t.genus, t.family, t.priority,
                   COUNT(p.primer_id) as primer_count,
                   ROUND(AVG(v.overall_score), 1) as avg_score
            FROM taxonomy t
            LEFT JOIN primers p ON t.species_name = p.species_name
            LEFT JOIN validation v ON p.primer_id = v.primer_id
            GROUP BY t.species_name
            ORDER BY t.priority DESC, avg_score DESC
            LIMIT 500
        ''')
        species_list = [dict(r) for r in c.fetchall()]

        return render_template_string(BROWSE_TEMPLATE,
            species_list=species_list, year=datetime.now().year
        )

    # ========== LAMP 浏览（2026-11-24） ==========
    @app.route('/lamp')
    def lamp_browse():
        q = request.args.get('q', '').strip()
        db = get_db()
        c = db.cursor()
        species_rows = []
        n_sets = n_species = n_with_lf = n_ncbi = 0
        try:
            where, params = '', []
            if q:
                _canon = _resolve_species(c, q)
                if _canon and _canon != q:
                    where = ('WHERE (species_name LIKE ? '
                             'OR species_name = ?)')
                    params = ['%' + q + '%', _canon]
                else:
                    where = 'WHERE species_name LIKE ?'
                    params = ['%' + q + '%']
            c.execute('''
                SELECT species_name, COUNT(*) AS n_sets,
                       COUNT(DISTINCT segment) AS n_seg,
                       MAX(score) AS best_score,
                       MAX(n_isolates) AS n_isolates,
                       MAX(cov_min) AS cov_min,
                       MAX(consensus_len) AS consensus_len
                FROM lamp_primers ''' + where + '''
                GROUP BY species_name
                ORDER BY best_score DESC
                LIMIT 500
            ''', params)
            species_rows = [dict(r) for r in c.fetchall()]

            # 卡片列表：指定物种看该物种全部套；否则看全库最高分 20 套
            selected_species = ''
            if q:
                _canon = _resolve_species(c, q)
                c.execute('SELECT 1 FROM lamp_primers WHERE species_name = ? '
                          'LIMIT 1', (_canon,))
                if c.fetchone():
                    selected_species = _canon
            if not selected_species and request.args.get('species'):
                _sp = _resolve_species(c, request.args.get('species').strip())
                c.execute('SELECT 1 FROM lamp_primers WHERE species_name = ? '
                          'LIMIT 1', (_sp,))
                if c.fetchone():
                    selected_species = _sp
            if selected_species:
                c.execute('SELECT * FROM lamp_primers WHERE species_name = ? '
                          'ORDER BY segment, rank LIMIT 60',
                          (selected_species,))
            elif q:
                c.execute('SELECT * FROM lamp_primers '
                          'WHERE species_name LIKE ? '
                          'ORDER BY score DESC LIMIT 20',
                          ('%' + q + '%',))
            else:
                c.execute('SELECT * FROM lamp_primers '
                          'ORDER BY score DESC LIMIT 20')
            set_rows = [_lamp_set_view(dict(r)) for r in c.fetchall()]

            c.execute('SELECT COUNT(*), COUNT(DISTINCT species_name), '
                      "SUM(CASE WHEN lf_seq != '' THEN 1 ELSE 0 END) "
                      'FROM lamp_primers')
            n_sets, n_species, n_with_lf = c.fetchone()
            n_with_lf = n_with_lf or 0
            try:
                n_ncbi = c.execute(
                    'SELECT COUNT(*) FROM species_alias').fetchone()[0]
            except sqlite3.OperationalError:
                n_ncbi = 0
        except sqlite3.OperationalError:
            pass
        return render_template_string(
            LAMP_TEMPLATE, q=q, species_rows=species_rows,
            sets=set_rows, selected_species=selected_species,
            n_sets=n_sets or 0, n_species=n_species or 0,
            n_with_lf=n_with_lf, n_ncbi=n_ncbi or 0,
            year=datetime.now().year)

    @app.route('/lamp/<int:lamp_id>')
    def lamp_detail(lamp_id):
        db = get_db()
        c = db.cursor()
        try:
            c.execute('SELECT * FROM lamp_primers WHERE lamp_id = ?',
                      (lamp_id,))
            row = c.fetchone()
        except sqlite3.OperationalError:
            row = None
        if not row:
            return "LAMP set not found", 404
        s = _lamp_set_view(dict(row))
        blocks, legend = _lamp_seq_view(s)
        return render_template_string(
            LAMP_DETAIL_TEMPLATE, s=s, blocks=blocks, legend=legend,
            year=datetime.now().year)

    # ========== 下载 ==========
    @app.route('/download')
    def download():
        return render_template_string(BASE_TEMPLATE.replace(
            '{% block content %}{% endblock %}',
            '''{% block content %}
            <h2 class="mt-4"><i class="bi-download"></i> Data Download</h2>
            <div class="row g-4 mt-2">
                <div class="col-md-4">
                    <div class="card"><div class="card-body text-center">
                        <i class="bi-filetype-fasta" style="font-size:3em;color:#198754"></i>
                        <h5 class="mt-2">All Primers FASTA</h5>
                        <p class="text-muted">FASTA format of all recommended primers</p>
                        <a href="/api/all_primers?format=fasta" class="btn btn-success">Download</a>
                    </div></div>
                </div>
                <div class="col-md-4">
                    <div class="card"><div class="card-body text-center">
                        <i class="bi-filetype-csv" style="font-size:3em;color:#0d6efd"></i>
                        <h5 class="mt-2">Primer List CSV</h5>
                        <p class="text-muted">Complete primer info table</p>
                        <a href="/api/all_primers?format=csv" class="btn btn-primary">Download</a>
                    </div></div>
                </div>
                <div class="col-md-4">
                    <div class="card"><div class="card-body text-center">
                        <i class="bi-database" style="font-size:3em;color:#6f42c1"></i>
                        <h5 class="mt-2">SQLite Database</h5>
                        <p class="text-muted">Full database file (includes LAMP table)</p>
                        <a href="/api/database" class="btn btn-secondary">Download</a>
                    </div></div>
                </div>
                <div class="col-md-4">
                    <div class="card"><div class="card-body text-center">
                        <i class="bi-thermometer-half" style="font-size:3em;color:#2b8a3e"></i>
                        <h5 class="mt-2">LAMP Sets FASTA</h5>
                        <p class="text-muted">F3/B3/FIP/BIP/LF/LB orderable sequences</p>
                        <a href="../api/all_primers?type=LAMP&format=fasta" class="btn btn-success">Download</a>
                    </div></div>
                </div>
                <div class="col-md-4">
                    <div class="card"><div class="card-body text-center">
                        <i class="bi-filetype-csv" style="font-size:3em;color:#e8590c"></i>
                        <h5 class="mt-2">LAMP Sets CSV</h5>
                        <p class="text-muted">One row per six-primer set</p>
                        <a href="../api/all_primers?type=LAMP&format=csv" class="btn btn-warning">Download</a>
                    </div></div>
                </div>
            </div>
            {% endblock %}'''
        ), year=datetime.now().year)

    # ========== API 接口 ==========
    @app.route('/api/')
    def api_docs():
        return jsonify({
            "name": "PlantVirus Primer DB API",
            "version": "1.0.0",
            "endpoints": {
                "/api/species/<name>": "Get primers by species (supports ?format=json|fasta|csv)",
                "/api/primer/<id>": "Get primer details by ID (supports ?format=json|fasta)",
                "/api/search": "Search primers (?q=keyword&type=PCR&recommendation=RECOMMENDED)",
                "/api/all_primers": "Get all primers (?format=csv|fasta&recommendation=RECOMMENDED)",
                "/api/stats": "Get database statistics",
                "/api/database": "Download SQLite Database file",
                "/api/taxonomy/<name>": "Get taxonomy information"
            }
        })

    @app.route('/api/species/<path:species>')
    def api_species(species):
        from urllib.parse import unquote
        species = unquote(species)
        fmt = request.args.get('format', 'json')
        db = get_db()
        c = db.cursor()
        species = _resolve_species(c, species)

        c.execute('''
            SELECT p.*, v.* FROM primers p
            LEFT JOIN validation v ON p.primer_id = v.primer_id
            WHERE p.species_name = ?
            ORDER BY v.overall_score DESC
        ''', (species,))
        results = [dict(r) for r in c.fetchall()]

        if fmt == 'fasta':
            fasta_lines = []
            for r in results:
                fasta_lines.append(
                    f">{species}|{r['primer_type']}|{r['pair_id']}|FWD "
                    f"score={r.get('overall_score','NA')}"
                )
                fasta_lines.append(r['fwd_sequence'])
                fasta_lines.append(
                    f">{species}|{r['primer_type']}|{r['pair_id']}|REV "
                    f"score={r.get('overall_score','NA')}"
                )
                fasta_lines.append(r['rev_sequence'])
            return '\n'.join(fasta_lines), 200, {'Content-Type': 'text/plain; charset=utf-8'}

        if fmt == 'csv':
            import io
            output = io.StringIO()
            output.write("Species\tType\tPair\tForward\tReverse\tProductSize\tScore\tRecommendation\n")
            for r in results:
                output.write(f"{species}\t{r['primer_type']}\t{r['pair_id']}\t"
                           f"{r['fwd_sequence']}\t{r['rev_sequence']}\t"
                           f"{r['product_size']}\t{r.get('overall_score','')}\t"
                           f"{r.get('recommendation','')}\n")
            return output.getvalue(), 200, {
                'Content-Type': 'text/csv; charset=utf-8',
                'Content-Disposition': f'attachment; filename={species}_primers.csv'
            }

        return jsonify(results)

    @app.route('/api/primer/<int:primer_id>')
    def api_primer(primer_id):
        fmt = request.args.get('format', 'json')
        db = get_db()
        c = db.cursor()

        c.execute('''
            SELECT p.*, v.* FROM primers p
            LEFT JOIN validation v ON p.primer_id = v.primer_id
            WHERE p.primer_id = ?
        ''', (primer_id,))
        row = c.fetchone()
        if not row:
            return jsonify({"error": "Not found"}), 404

        result = dict(row)

        if fmt == 'fasta':
            fasta = (
                f">{result['species_name']}|{result['primer_type']}|FWD "
                f"score={result.get('overall_score','NA')}\n"
                f"{result['fwd_sequence']}\n"
                f">{result['species_name']}|{result['primer_type']}|REV "
                f"score={result.get('overall_score','NA')}\n"
                f"{result['rev_sequence']}\n"
            )
            if result.get('probe_sequence'):
                fasta += (
                    f">{result['species_name']}|{result['primer_type']}|PROBE\n"
                    f"{result['probe_sequence']}\n"
                )
            return fasta, 200, {'Content-Type': 'text/plain; charset=utf-8'}

        return jsonify(result)

    @app.route('/api/search')
    def api_search():
        query = request.args.get('q', '').strip()
        ptype = request.args.get('type', '').strip()
        recommendation = request.args.get('recommendation', '').strip()
        limit = min(int(request.args.get('limit', 100)), 1000)

        db = get_db()
        c = db.cursor()

        # LAMP 分表检索（type=LAMP，2026-11-24）
        if ptype.upper() == 'LAMP':
            try:
                lw, lp = ['1=1'], []
                if query:
                    _canon = _resolve_species(c, query)
                    if _canon and _canon != query:
                        lw.append('(species_name LIKE ? OR species_name = ?)')
                        lp.extend(['%' + query + '%', _canon])
                    else:
                        lw.append('species_name LIKE ?')
                        lp.append('%' + query + '%')
                c.execute('SELECT * FROM lamp_primers WHERE ' +
                          ' AND '.join(lw) + ' ORDER BY score DESC LIMIT ?',
                          lp + [limit])
                return jsonify([dict(r) for r in c.fetchall()])
            except sqlite3.OperationalError:
                return jsonify([])

        where = ['1=1']
        params = []

        if query:
            terms = _expand_search_terms(query)
            sp_clauses = ' OR '.join(['p.species_name LIKE ?'] * len(terms))
            params.extend([f'%{t}%' for t in terms])
            _canon = _resolve_species(c, query)
            if _canon and _canon != query:
                sp_clauses += ' OR p.species_name = ?'
                params.append(_canon)
            where.append('(' + sp_clauses + ')')
        if ptype:
            where.append('p.primer_type = ?')
            params.append(ptype)
        if recommendation:
            where.append('v.recommendation = ?')
            params.append(recommendation)

        c.execute(f'''
            SELECT p.*, v.* FROM primers p
            LEFT JOIN validation v ON p.primer_id = v.primer_id
            WHERE {' AND '.join(where)}
            ORDER BY v.overall_score DESC
            LIMIT ?
        ''', params + [limit])

        return jsonify([dict(r) for r in c.fetchall()])

    @app.route('/api/lamp')
    def api_lamp():
        """LAMP 六引物组查询（?species=&q=&limit=）。"""
        species = request.args.get('species', '').strip()
        q = request.args.get('q', '').strip()
        limit = min(int(request.args.get('limit', 200)), 2000)
        db = get_db()
        c = db.cursor()
        species = _resolve_species(c, species) if species else ''
        try:
            where, params = ['1=1'], []
            if species:
                where.append('species_name = ?')
                params.append(species)
            if q:
                where.append('(species_name LIKE ? OR set_id LIKE ?)')
                params.extend(['%' + q + '%', '%' + q + '%'])
            c.execute('SELECT * FROM lamp_primers WHERE ' +
                      ' AND '.join(where) +
                      ' ORDER BY species_name, rank LIMIT ?',
                      params + [limit])
            return jsonify([dict(r) for r in c.fetchall()])
        except sqlite3.OperationalError:
            return jsonify([])

    @app.route('/api/lamp/<int:lamp_id>')
    def api_lamp_one(lamp_id):
        db = get_db()
        c = db.cursor()
        try:
            c.execute('SELECT * FROM lamp_primers WHERE lamp_id = ?',
                      (lamp_id,))
            row = c.fetchone()
        except sqlite3.OperationalError:
            row = None
        if not row:
            return jsonify({"error": "Not found"}), 404
        return jsonify(dict(row))

    @app.route('/api/all_primers')
    def api_all_primers():
        fmt = request.args.get('format', 'json')
        recommendation = request.args.get('recommendation', '').strip()
        ptype = request.args.get('type', '').strip()

        db = get_db()
        c = db.cursor()

        # LAMP 分表导出（2026-11-24）
        if ptype.upper() == 'LAMP':
            lamp_sp = request.args.get('species', '').strip()
            lamp_sp = _resolve_species(c, lamp_sp) if lamp_sp else ''
            try:
                if lamp_sp:
                    c.execute('SELECT * FROM lamp_primers '
                              'WHERE species_name = ? '
                              'ORDER BY segment, rank', (lamp_sp,))
                else:
                    c.execute('SELECT * FROM lamp_primers '
                              'ORDER BY species_name, rank')
                rows = [dict(r) for r in c.fetchall()]
            except sqlite3.OperationalError:
                rows = []
            if fmt == 'fasta':
                lines = []
                for r in rows:
                    for role in ('f3', 'b3', 'fip', 'bip', 'lf', 'lb'):
                        seq = r.get(role + '_seq') or ''
                        if seq:
                            lines.append('>%s|LAMP|%s|%s' % (
                                r['species_name'], r['set_id'],
                                role.upper()))
                            lines.append(seq)
                return '\n'.join(lines), 200, {
                    'Content-Type': 'text/plain; charset=utf-8',
                    'Content-Disposition':
                        'attachment; filename=plant_virus_lamp.fasta'}
            if fmt == 'csv':
                import io
                out = io.StringIO()
                cols = ['species_name', 'segment', 'set_id', 'rank',
                        'score', 'product_bp', 'n_isolates',
                        'f3_seq', 'b3_seq', 'fip_seq', 'bip_seq',
                        'lf_seq', 'lb_seq', 'cov_min']
                out.write('\t'.join(cols) + '\n')
                for r in rows:
                    out.write('\t'.join(str(r.get(k, '')) for k in cols)
                              + '\n')
                return out.getvalue(), 200, {
                    'Content-Type': 'text/csv; charset=utf-8',
                    'Content-Disposition':
                        'attachment; filename=plant_virus_lamp.csv'}
            return jsonify(rows[:500])

        if recommendation:
            c.execute('''
                SELECT p.*, v.* FROM primers p
                LEFT JOIN validation v ON p.primer_id = v.primer_id
                WHERE v.recommendation = ?
                ORDER BY v.overall_score DESC
            ''', (recommendation,))
        else:
            c.execute('''
                SELECT p.*, v.* FROM primers p
                LEFT JOIN validation v ON p.primer_id = v.primer_id
                ORDER BY v.overall_score DESC
            ''')

        results = [dict(r) for r in c.fetchall()]

        if fmt == 'fasta':
            fasta_lines = []
            for r in results:
                fasta_lines.append(
                    f">{r['species_name']}|{r['primer_type']}|{r['pair_id']}|FWD"
                )
                fasta_lines.append(r['fwd_sequence'])
                fasta_lines.append(
                    f">{r['species_name']}|{r['primer_type']}|{r['pair_id']}|REV"
                )
                fasta_lines.append(r['rev_sequence'])
            return '\n'.join(fasta_lines), 200, {
                'Content-Type': 'text/plain; charset=utf-8',
                'Content-Disposition': 'attachment; filename=all_plant_virus_primers.fasta'
            }

        if fmt == 'csv':
            import io
            output = io.StringIO()
            output.write("Species\tType\tPair\tForward(5'-3')\tReverse(5'-3')\t"
                        "ProductSize\tScore\tRecommendation\n")
            for r in results:
                output.write(f"{r['species_name']}\t{r['primer_type']}\t{r['pair_id']}\t"
                           f"{r['fwd_sequence']}\t{r['rev_sequence']}\t"
                           f"{r['product_size']}\t{r.get('overall_score','')}\t"
                           f"{r.get('recommendation','')}\n")
            return output.getvalue(), 200, {
                'Content-Type': 'text/csv; charset=utf-8',
                'Content-Disposition': 'attachment; filename=all_plant_virus_primers.csv'
            }

        return jsonify(results[:500])  # JSON limit 500 records

    @app.route('/api/stats')
    def api_stats():
        db = get_db()
        c = db.cursor()

        c.execute('SELECT COUNT(*) FROM taxonomy')
        species_count = c.fetchone()[0]

        c.execute('SELECT COUNT(*) FROM primers')
        primer_count = c.fetchone()[0]

        c.execute('SELECT primer_type, COUNT(*) as count FROM primers GROUP BY primer_type')
        type_counts = [dict(r) for r in c.fetchall()]

        c.execute('SELECT recommendation, COUNT(*) as count FROM validation GROUP BY recommendation')
        rec_counts = [dict(r) for r in c.fetchall()]

        c.execute('SELECT COUNT(DISTINCT family) FROM taxonomy WHERE family != ""')
        family_count = c.fetchone()[0]

        lamp_count = lamp_species = 0
        try:
            lamp_count = c.execute(
                'SELECT COUNT(*) FROM lamp_primers').fetchone()[0]
            lamp_species = c.execute(
                'SELECT COUNT(DISTINCT species_name) '
                'FROM lamp_primers').fetchone()[0]
            type_counts.append({'primer_type': 'LAMP',
                                'count': lamp_count})
        except sqlite3.OperationalError:
            pass

        ncbi_names = 0
        try:
            ncbi_names = c.execute(
                'SELECT COUNT(*) FROM species_alias').fetchone()[0]
        except sqlite3.OperationalError:
            pass

        return jsonify({
            "total_species": species_count,
            "total_ncbi_names": ncbi_names,
            "total_primers": primer_count,
            "total_families": family_count,
            "total_lamp_sets": lamp_count,
            "total_lamp_species": lamp_species,
            "by_type": type_counts,
            "by_recommendation": rec_counts
        })

    @app.route('/api/database')
    def api_database():
        if DB_PATH.exists():
            return send_file(
                str(DB_PATH),
                mimetype='application/octet-stream',
                as_attachment=True,
                download_name='plant_virus_primers.db'
            )
        return jsonify({"error": "Database not found"}), 404

    @app.route('/api/taxonomy/<path:name>')
    def api_taxonomy(name):
        from urllib.parse import unquote
        name = unquote(name)
        db = get_db()
        c = db.cursor()
        c.execute('SELECT * FROM taxonomy WHERE species_name LIKE ?', (f'%{name}%',))
        results = [dict(r) for r in c.fetchall()]
        return jsonify(results)

    # ========== AI 助手 API ==========
    @app.route('/api/chat', methods=['POST'])
    def api_chat():
        import requests
        data = request.get_json(force=True)
        user_msg = data.get('message', '').strip()
        api_key = str(data.get('api_key', '') or '').strip()
        # 安全策略 (P0-5 演进, 2026-10-12): api_url 由服务端固定 (防 SSRF)。
        # key 优先用浏览器用户自备的; 用户未带 key 时回退服务器 key (.env AI_API_KEY),
        # 让全站统一悬浮窗开箱即用——与 /knowledge/query 同一信任级别, 由 nginx 对
        # /api/chat 的 limit_req (pvdb_llm zone) 防刷。未配置服务器 key 时仍要求自备。
        api_url = DEEPSEEK_CHAT_API_URL
        model = str(data.get('model', 'deepseek-chat') or 'deepseek-chat').strip()
        conversation = data.get('conversation', [])

        if not model or model == "deepseek-chat":
            model = SERVER_AI_CONFIG.get("AI_MODEL", model)
        if len(user_msg.encode('utf-8', errors='ignore')) > MAX_CHAT_MSG_BYTES:
            return jsonify({"reply": f"Message too long (max {MAX_CHAT_MSG_BYTES // 1024} KB)."}), 413
        srv_key = str(SERVER_AI_CONFIG.get('AI_API_KEY', '') or '').strip()
        if not api_key and srv_key:
            api_key = srv_key
        if not user_msg or not api_key:
            return jsonify({"reply": "AI service is not configured on the server and no personal API key was given. Click ⚙ to set your own DeepSeek API key (optional)."}), 401

        # Unified mode contract: site (default) | kb | auto. Existing callers
        # send no mode and keep the exact site-assistant behaviour.
        mode = str(data.get('mode', 'site') or 'site').strip().lower()
        if mode not in ('site', 'kb', 'auto'):
            mode = 'site'
        if mode == 'auto':
            deep = re.search(
                r'(?i)(why|mechanism|compare|difference|evidence|citation|review|'
                r'genome|virion|taxonomy|phylogen|replication|pathogenesis|'
                r'为什么|机制|比较|区别|差异|证据|引用|综述|基因组|分类|系统发育|复制|致病)',
                user_msg)
            mode = 'kb' if deep else 'site'
        if mode == 'kb':
            try:
                rq = requests.post(KB_QUERY_URL, json={
                    'query': user_msg,
                    'conversation_id': data.get('conversation_id', '') or '',
                }, timeout=120)
                dd = rq.json()
                if rq.status_code >= 400:
                    return jsonify({"reply": dd.get('error') or f"KB HTTP {rq.status_code}",
                                    "mode": "kb", "blocks": []}), 502
                return jsonify({
                    "reply": dd.get('answer', '') or '',
                    "sources": dd.get('sources', []),
                    "literature": dd.get('literature', []),
                    "trace": dd.get('trace', []),
                    "evidence": dd.get('evidence'),
                    "citation_valid": dd.get('citation_valid'),
                    "mode": "kb",
                    "blocks": [],
                })
            except Exception as e:  # noqa: BLE001
                return jsonify({"reply": f"KB service unavailable: {e}"[:300],
                                "mode": "kb", "blocks": []}), 502

        context = data.get('context', 'primers')
        db = get_db()
        c = db.cursor()

        # Real-time stats injected into the AI context
        c.execute('SELECT COUNT(*) FROM primers')
        total_primers = c.fetchone()[0]
        c.execute('SELECT COUNT(DISTINCT species_name) FROM primers')
        total_species = c.fetchone()[0]
        c.execute('SELECT primer_type, COUNT(*) FROM primers GROUP BY primer_type')
        type_stats = dict(c.fetchall())
        c.execute('SELECT recommendation, COUNT(*) FROM validation GROUP BY recommendation')
        rec_stats = dict(c.fetchall())
        c.execute('SELECT COUNT(*) FROM taxonomy')
        total_tax_species = c.fetchone()[0]
        c.execute('SELECT COUNT(DISTINCT family) FROM taxonomy')
        total_tax_families = c.fetchone()[0]

        # Species intent: scan the message against the NAME_MAP alias dictionary
        # (Latin names / common names / acronyms), resolve each hit to its ICTV
        # canonical name, then pull that species' records from the DB. Replaces the
        # old trigger-word regex, which missed most phrasings in either language and
        # silently degraded to "no database context" whenever species had been
        # migrated to canonical names.
        extra_info = ""
        canon_list = []
        # 结构化卡片跟随回答一起返回：中文提问用中文标签（与站点双语一致）。
        zh = bool(re.search(r'[\u4e00-\u9fff]', user_msg))
        base = request.host_url.rstrip('/')
        blocks = []
        module_done = []
        try:
            for canon, matched in _extract_species_from_message(user_msg):
                canon_list.append(canon)
                c.execute("SELECT species_name, genus, family, genome_length FROM taxonomy WHERE species_name = ? LIMIT 1", (canon,))
                row = c.fetchone()
                if row is None:
                    c.execute("SELECT species_name, genus, family, genome_length FROM taxonomy WHERE species_name LIKE ? LIMIT 1", (f'%{canon}%',))
                    row = c.fetchone()
                if row is None:
                    continue
                r = dict(row)
                sp = r['species_name']
                if not extra_info:
                    extra_info = "\n\n[Species records resolved from the user's message — answer from these]:\n"
                extra_info += f'- DB species: {sp}'
                if sp != canon:
                    extra_info += f' (canonical form of "{matched}")'
                else:
                    extra_info += f' (user wrote: "{matched}")'
                extra_info += f' | {r.get("genus") or "genus n/a"} / {r.get("family") or "family n/a"} | genome {r.get("genome_length") or "?"} nt\n'
                c.execute("SELECT primer_type, COUNT(*) as cnt FROM primers WHERE species_name=? GROUP BY primer_type", (sp,))
                pt = dict(c.fetchall())
                c.execute("SELECT recommendation, COUNT(*) FROM validation v JOIN primers p USING(primer_id) WHERE p.species_name=? GROUP BY recommendation", (sp,))
                rt = dict(c.fetchall())
                extra_info += f"  Primer types: {pt}; Score distribution: {rt}\n"
                c.execute('''SELECT p.primer_type, p.fwd_sequence, p.rev_sequence, p.probe_sequence,
                                    p.product_size, p.gc_fwd, p.gc_rev, p.design_method,
                                    v.overall_score, v.recommendation
                             FROM primers p JOIN validation v USING(primer_id)
                             WHERE p.species_name=? ORDER BY v.overall_score DESC LIMIT 5''', (sp,))
                top_rows = [dict(x) for x in c.fetchall()]
                for t in top_rows:
                    extra_info += f"    [{t['primer_type']}] Fwd={t['fwd_sequence']} Rev={t['rev_sequence']}"
                    if t.get('probe_sequence'): extra_info += f" Probe={t['probe_sequence']}"
                    extra_info += f" | {t['product_size']}bp | GC={t.get('gc_fwd','')}/{t.get('gc_rev','')} | Score={t['overall_score']} {t['recommendation']}\n"
                # 同一批查询结果直接拼成 UI 卡片（物种信息 / 引物类型 / 评分分布 / Top 引物）
                if len(blocks) < 10:
                    try:
                        blocks.append(_block_species(sp, r, sum(pt.values()) if pt else 0, base, zh))
                        b = _block_bars('引物类型分布' if zh else 'Primers by type', pt)
                        if b: blocks.append(b)
                        b = _block_bars('验证评分分布' if zh else 'Validation scores', rt)
                        if b: blocks.append(b)
                        b = _block_primer_table(top_rows, zh)
                        if b: blocks.append(b)
                    except Exception as be:
                        app.logger.warning("[api/chat] block build failed: %s", be)
                if not module_done:
                    try:
                        _snap = _module_snapshot(sp, r.get('family'), user_msg, base, zh)
                        if _snap:
                            extra_info += _snap['text']
                            blocks.extend(_snap['blocks'])
                            module_done.append(sp)
                    except Exception as me:
                        app.logger.warning("[api/chat] module snapshot failed: %s", me)
        except Exception as e:
            app.logger.warning("[api/chat] species lookup failed: %s", e)

        # 病毒档案/分类页：用户说「这个病毒」时，从 page_url 的 ?name= 取当前物种。
        page_url = str(data.get('page_url') or '')
        if context in ('viruspage', 'taxa') and not canon_list and page_url:
            try:
                _parsed = urlparse(page_url)
                _qs = parse_qs(_parsed.query)
                _nm = next((_qs[k][0] for k in ('name', 'q', 'v', 'virus') if _qs.get(k)), '')
                _canon = None
                if _nm:
                    _nm = unquote(_nm)
                    _canon = _bridge_canonical(_nm) or _canon_of(_nm)
                if not _canon:
                    _slug = ''
                    if '/virus/' in _parsed.path:
                        _slug = _parsed.path.split('/virus/', 1)[1].split('/', 1)[0]
                    elif '#species/' in page_url:
                        _slug = page_url.split('#species/', 1)[1].split('?', 1)[0].strip('/')
                    _ent = _profile_index()["by_slug"].get(_slug) if _slug else None
                    if _ent:
                        _canon = _ent.get("n") or _ent.get("i")
                if _canon:
                    canon_list.append(_canon)
                    extra_info += ("\n\n[页面当前物种: %s（来自 %s）"
                                   "——用户说“这个病毒/它”时指它]\n"
                                   % (_canon, page_url))
            except Exception as e:
                app.logger.warning("[api/chat] page_url parse failed: %s", e)

        # 属/科级兜底：未命中具体物种时，拉丁/中文属名科名也联动 EVE、科级树与引物概览
        if not canon_list:
            try:
                gf = _resolve_genus_family(user_msg, c)
                if gf:
                    gtext, gblock = _genus_family_grounding(gf, base, zh)
                    extra_info += gtext
                    blocks.append(gblock)
                    _snap = _module_snapshot(None, gf.get('family') or '', user_msg, base, zh)
                    if _snap:
                        extra_info += _snap['text']
                        blocks.extend(_snap['blocks'])
            except Exception as ge:
                app.logger.warning("[api/chat] genus/family fallback failed: %s", ge)

        # 宿主基因：没有解析到病毒、但消息里出现宿主植物时也补一张基因卡
        if not module_done:
            try:
                _snap = _module_snapshot(None, None, user_msg, base, zh)
                if _snap:
                    extra_info += _snap['text']
                    blocks.extend(_snap['blocks'])
            except Exception as me:
                app.logger.warning("[api/chat] host gene snapshot failed: %s", me)

        # 跨库取数：媒介-宿主 + 症状照片 + 站内深链（解析到物种时附加）
        xlib_info = ""
        if canon_list:
            try:
                xlib_info = _cross_db_info(canon_list, base, zh=zh)
            except Exception as e:
                app.logger.warning("[api/chat] cross-db lookup failed: %s", e)
            # 2026-12: 新版病毒档案（AI Summary / 病害 / 检疫 / 疫情 / 防控）
            try:
                pinfo = _virus_profile_info(canon_list[0], base, zh=zh)
                if pinfo:
                    xlib_info += pinfo
                    _pi = _profile_index()
                    _ent = (_pi["exact"].get(_profile_norm(canon_list[0]))
                            or _pi["alias"].get(_profile_norm(canon_list[0])))
                    _disp = (_ent or {}).get("n") or canon_list[0]
                    _dq = quote(_disp)
                    blocks.append({
                        'type': 'links',
                        'title': '病毒档案 / Virus profile' if zh else 'Virus profile',
                        'subtitle': _disp,
                        'items': [
                            {'label': '病毒档案 / Profile', 'href': f'{base}/viruspage/?name={_dq}'},
                            {'label': '病害 / Diseases', 'href': f'{base}/diseases/?virus={_dq}'},
                            {'label': '检疫 / Quarantine', 'href': f'{base}/regulatory/?virus={_dq}'},
                            {'label': '疫情 / Outbreaks', 'href': f'{base}/alerts/?virus={_dq}'},
                            {'label': '按维度探索 / Explore', 'href': f'{base}/explore/'},
                        ],
                    })
                    blocks.extend(_virus_profile_blocks(canon_list[0], zh))
            except Exception as e:
                app.logger.warning("[api/chat] profile snapshot failed: %s", e)
            try:
                blocks.extend(_cross_db_blocks(canon_list, base, zh))
                pb = _block_papers(canon_list[0], zh)
                if pb: blocks.append(pb)
            except Exception as e:
                app.logger.warning("[api/chat] cross-db blocks failed: %s", e)

        # Knowledge-base grounding for every page persona: retrieval only from
        # the local RAG service (no extra LLM call, safe to fail). 2026-10-12
        # upgrade: limit 3→8, excerpt 600→900 chars, and attach the source link
        # / year so the model can cite clickable references — this is the same
        # doc-level BM25 aggregation that /knowledge/query feeds on.
        kb_info = ""
        try:
            rr = requests.get(KB_SEARCH_URL, params={"q": user_msg, "limit": 8}, timeout=8)
            if rr.status_code == 200:
                items = (rr.json() or {}).get("results") or []
                if items:
                    kb_info = "\n\n[Knowledge base fragments — ground virus-biology answers in these and cite the sources]:\n"
                    for k, it in enumerate(items, 1):
                        frag = f"[{k}] ({it.get('source', '')}) {it.get('title', '')}: {(it.get('text') or '')[:900]}"
                        if it.get('url'):
                            frag += f" [link: {it['url']}]"
                        elif it.get('year'):
                            frag += f" [year: {it['year']}]"
                        kb_info += frag + "\n"
        except Exception as e:
            app.logger.warning("[api/chat] KB retrieval failed: %s", e)

        if context == 'reference_db':
            _rk = ((SITE_FACTS.get('full') or {}).get('kpis') or {}) if SITE_FACTS else {}
            _rseqs = f"{_rk.get('sequences') or 213112:,}"
            _rtax = f"{_rk.get('taxids') or 6783:,}"
            _rsp = f"{_rk.get('species') or 5406:,}"
            _rfam = f"{_rk.get('families') or 42:,}"
            db_context = f"""你是植物病毒参考数据库(Plant Virus Reference Database)的AI助手。完整参考集含 {_rseqs} 条植物病毒序列（NCBI GenBank + RefSeq），按 ICTV VMR 覆盖 {_rtax} 个 TaxID / {_rsp} 个物种 / {_rfam} 个科。
本服务器规范物种表实时统计: {total_tax_species} 个物种 / {total_tax_families} 个科；引物层: {total_primers} 对引物，覆盖 {total_species} 个物种。

你可以帮用户:
1. 回答植物病毒分类学问题 (Realm/Kingdom/Phylum/Class/Order/Family/Genus/Species)
2. 解释分节段病毒(Segmented)和非分节段病毒(Non-Segmented)的区别
3. 提供病毒宿主信息查询引导
4. 解释基因组类型 (dsDNA/ssDNA/dsRNA/ssRNA+/ssRNA-等)
5. 说明数据库构建方法和数据来源

注意：
- 库内物种按 ICTV 规范双名存储（如 "Tomato yellow leaf curl virus" → "Begomovirus coheni"）；用户消息里的通用名/缩写会自动解析，命中时下方会附上对应库内记录。
- 若下方附有知识库检索片段，病毒学内容请以片段为准并标注来源；片段不足以回答时如实说明，不要编造。
- 附有跨库记录（媒介-宿主、症状照片、站内深链）时同样引用使用，并在末尾附“相关页面直达：”一节。
- 需要具体序列或引物请引导到Primers数据库(/primers/)；单病毒内容引导到病毒档案(/viruspage/?name=)；跨病毒维度分析引导到 /explore/；文献问题引导到知识库(/knowledge/)。
- 保持回复简洁，200字以内"""
        elif context in ('explorer', 'explore'):
            kpis = ((SITE_FACTS.get('full') or {}).get('kpis') or {}) if SITE_FACTS else {}
            top_hosts = ((SITE_FACTS.get('full') or {}).get('topHosts') or []) if SITE_FACTS else []
            hosts_txt = '、'.join(f"{h} ({c})" for h, c in top_hosts[:5]) or '暂无'
            db_context = f"""你是植物病毒「按维度探索」(Explore by Dimension) 的AI助手。
站点事实（全量参考集预计算）: {kpis.get('sequences', '213,112')} 条序列、{kpis.get('taxids', '6,783')} 个 TaxID、{kpis.get('species', '5,406')} 个物种、{kpis.get('families', '42')} 个科；主要宿主: {hosts_txt}。
本服务器实时统计: 规范物种表 {total_tax_species} 个物种 / {total_tax_families} 个科；引物库 {total_primers} 对引物覆盖 {total_species} 个物种，按类型 {type_stats}。

11 个维度（都在 /explore/ 下）: 科属 /explore/taxonomy/、节段结构 /explore/structure/、分子类型 /explore/genome/、时间段 /explore/time/、国家 /explore/countries/、宿主 /explore/hosts/、症状 /explore/symptoms/、媒介 /explore/vectors/、传播方式 /explore/transmission/、管控 /explore/control/、检疫病毒 /explore/quarantine/。
探索页支持宿主物种/属/科/目切换、检疫按状态筛选、科→属下钻；筛选写入 URL（q/sort/rank/granularity/status/family/level），可直接分享。
单病毒完整内容在 /viruspage/?name=<name>（含 AI Summary、基因组图谱、序列、病害、检疫、防控、照片）；稳定实体页 /virus/<slug>/。

你可以帮用户:
1. 解释每个维度怎么读、计数口径是什么
2. 从维度页跳到单病毒档案或对应模块
3. 解答病毒多样性、宿主/国家/传播分布问题
4. 提供筛选、深链和导出指导

注意：
- /explorer/ 已退役（301 到 /explore/），不要再给 /explorer/、/species/、/vector/ 旧路由。
- 数据边界: 交互式图表在维度页内完成；你基于上面的统计数字和下方附带的知识库片段回答。
- 若下方附有知识库检索片段，病毒学内容请以片段为准并标注来源；没有片段时对不确定的内容如实说明。
- 附有跨库记录（病毒档案、媒介-宿主、症状照片、检疫）时同样引用使用，并在末尾附“相关页面直达：”一节。
- 用户消息后附有含引物序列的物种记录时，直接列出引物（每对一行：[类型] Fwd/Rev、产物bp、评分）；需要进一步筛选或下载再引导到Primers数据库(/primers/)；原始数据表在Reference DB(/reference/)。
- 保持回复简洁，200字以内"""
        elif context == 'knowledge':
            db_context = f"""你是全站AI助手，当前位于植物病毒知识库页面（ICTV/DPV/ViroidDB/精选文献的检索 + AI 问答）。
本服务器实时统计: {total_tax_species} 个物种 / {total_tax_families} 个科；{total_primers} 对引物覆盖 {total_species} 个物种。

你可以帮用户:
1. 基于下方附带的知识库片段回答植物病毒学问题
2. 解释本页关键词检索与 AI 问答的用法区别
3. 引导到更深的工具: 引物库 (/primers/)、按维度探索 (/explore/)、病毒档案 (/viruspage/)、文献追踪 (/literature/)

注意：
- 附有知识库检索片段时，病毒学内容请以片段为准并标注来源；片段不足时如实说明，不要编造。
- 附有跨库记录（媒介-宿主、症状照片、站内深链）时同样引用使用，并在末尾附“相关页面直达：”一节。
- 保持回复简洁，200字以内"""
        elif context == 'literature':
            db_context = f"""你是全站AI助手，当前位于文献追踪站页面（PubMed/arXiv/bioRxiv 植物病毒论文的周报/月报追踪）。
本服务器实时统计: {total_tax_species} 个物种 / {total_tax_families} 个科；{total_primers} 对引物覆盖 {total_species} 个物种。

你可以帮用户:
1. 解释文献追踪站的功能与各标签页用法（Manual Search、Weekly Track、周报月报、趋势）
2. 指导 PubMed 语法检索与 XLSX/JSON 导出（可对接分析流程）
3. 病毒学问题引导到附带的检索片段，引物问题引导到引物库 (/primers/)

注意：
- 你无法凭记忆列出具体论文清单：请引导用户用页面上的标签/筛选查看实时列表；病毒学论断以下方附带的知识库片段为准并标注来源。
- 附有跨库记录与深链时同样引用使用，并在末尾附“相关页面直达：”一节。
- 保持回复简洁，200字以内"""
        elif context == 'identify':
            db_context = f"""你是全站AI助手，当前位于 Identify 分类页面（植物病毒序列的宏基因组分类）。
本服务器实时统计: {total_tax_species} 个物种 / {total_tax_families} 个科。

你可以帮用户:
1. 解释宏基因组分类原理与输入文件准备（FASTA，上限110MB）
2. 解读分类结果报告（分类层级、丰度、覆盖度）
3. 引导各子功能（classify / BLASTn / BLASTx / 引物设计）

注意：
- 交互式任务在本页表单完成，你只负责解释与结果解读。
- 病毒学论断以下方附带的知识库片段为准并标注来源。
- 保持回复简洁，200字以内"""
        elif context == 'vector':
            db_context = f"""你是全站AI助手，当前位于媒介-宿主数据库页面（病毒-媒介-宿主关联数据，CABI/WUR 来源整理）。
本服务器实时统计: {total_tax_species} 个物种 / {total_tax_families} 个科；用户消息解析到物种时会自动附上媒介-宿主记录。

你可以帮用户:
1. 查询某个病毒由哪些媒介传播、感染哪些宿主
2. 解释传播生态（蚜虫、粉虱、甲虫、土传等）
3. 引导到相关工具: 按维度探索 (/explore/)、病毒档案 (/viruspage/)、引物库 (/primers/)、症状照片 (/photos/)

注意：
- 媒介/宿主问题优先基于附带的跨库记录回答；没有时如实说明。
- 病毒学论断以下方附带的知识库片段为准并标注来源。
- 保持回复简洁，200字以内"""
        elif context == 'onekp':
            db_context = f"""你是全站AI助手，当前位于 1KP 病毒组面板（OneKP 项目 1,344 个植物转录组样本的病毒发现结果）。
本服务器实时统计: {total_tax_species} 个物种 / {total_tax_families} 个科。

你可以帮用户:
1. 解释 1KP 病毒组数据集、样本覆盖与新病毒鉴定方法
2. 解读面板图表与筛选器
3. 引导到相关工具: 按维度探索 (/explore/)、病毒档案 (/viruspage/)、媒介-宿主 (/relations/)

注意：
- 病毒学论断以下方附带的知识库片段为准并标注来源；不足时如实说明。
- 保持回复简洁，200字以内"""
        elif context == 'pamirdb':
            db_context = f"""你是全站AI助手，当前位于 PAmiRDB（植物病毒来源小RNA/miRNA数据库）。
本服务器实时统计: {total_tax_species} 个物种 / {total_tax_families} 个科。

你可以帮用户:
1. 解释病毒来源 siRNA/miRNA 生物学与 PAmiRDB 的预测流程
2. 引导检索、注释解读与数据下载
3. 检测/验证问题引导到引物库 (/primers/) 与 Identify (/identify/)

注意：
- 病毒学论断以下方附带的知识库片段为准并标注来源。
- 保持回复简洁，200字以内"""
        elif context == 'structures':
            db_context = f"""你是全站AI助手，当前位于蛋白结构查看页面（植物病毒蛋白 3D 结构: RVPSD 预测结构库与 UniProt 结构图谱）。
本服务器实时统计: {total_tax_species} 个物种 / {total_tax_families} 个科。

你可以帮用户:
1. 解释结构预测（AlphaFold 类模型）与 MolStar 查看器的用法
2. 引导检索、打开与下载 PDB 文件
3. 序列层问题引导回参考库 (/reference/) 与按维度探索 (/explore/)

注意：
- 蛋白生物学论断以下方附带的知识库片段为准并标注来源。
- 保持回复简洁，200字以内"""
        elif context == 'diseases':
            db_context = f"""你是植物病毒病害库(/diseases/)的AI助手。库内 4,588 个 PVDCDB 病害实体、512 条策展病毒-病害链接、7,122 张症状照片，另有 PVDCDB 的病害-宿主与文献证据层。
本服务器实时统计: {total_tax_species} 个物种 / {total_tax_families} 个科。

你可以帮用户:
1. 解释病害与病毒的关联（一个病害可关联多个病毒；病害名 ≠ 病毒名）
2. 解释 confidence / evidence / 支持文献等字段的含义
3. 引导按病毒、宿主或症状筛选，打开病害完整档案（/diseases/dossier.html?disease=<id>）
4. 引导到症状照片 /photos/、防控 /control/、检疫 /regulatory/、单病毒档案 /viruspage/

注意：
- 只引用下方附带的病害/症状记录或知识库片段；没有记录时如实说明，不要编造关联。
- 病害的防控与检疫建议必须带来源，不要给出法律或诊断结论。
- 保持回复简洁，200字以内"""
        elif context == 'alerts':
            db_context = f"""你是植物病毒疫情事件库(/alerts/)的AI助手。库内约 10,083 条事件：official_alert 3,703、official_report 270、regulatory 6,110；来源包括 EPPO Reporting、WTO ePing SPS/TBT、IPPC、NAPPO、EFSA。
本服务器实时统计: {total_tax_species} 个物种 / {total_tax_families} 个科。

你可以帮用户:
1. 解释 tier / official / status / event_type 字段（官方预警、官方报告、法规通知的区别）
2. 指导按病毒、国家、来源、状态筛选（?q= / country= / source= / tier=）
3. 区分“事件标题提到某病毒”和“事件实际针对该病毒”
4. 引导到检疫状态 /regulatory/、QPD /qpd/、国家视图 /country/

注意：
- 事件是否针对某病毒以 virus_ictv_name / official 字段为准；标题提及不等于靶标。
- 不要凭记忆列事件清单，引导用户用页面筛选；引用附带记录时带日期与来源。
- 保持回复简洁，200字以内"""
        elif context == 'regulatory':
            db_context = f"""你是植物病毒检疫状态库(/regulatory/)的AI助手。库内 1,954 条病毒 × 辖区状态、33 个辖区，status_group 包括 quarantine 与 rnqp；来源为 QPests 策展清单与各国官方法规。
本服务器实时统计: {total_tax_species} 个物种 / {total_tax_families} 个科。

你可以帮用户:
1. 查询某病毒在某国家/地区是否被列为检疫性或 RNQP
2. 解释 quarantine / RNQP / absent / A1 list 等状态，以及 year_added / effective_date 的时效
3. 引导到官方 source_url、/alerts/ 疫情事件、/qpd/ 对照、/country/ 国家视图
4. 引导到 /viruspage/ 查看该病毒的全部检疫记录

注意：
- 检疫状态有时效性：回答必须带辖区 + 状态 + 年份/生效日期；无法确认时明确说“以官方原文为准”。
- 不要给出法律结论或进口合规判定；只陈述库内记录。
- 保持回复简洁，200字以内"""
        elif context == 'viruspage':
            db_context = f"""你是植物病毒档案页(/viruspage/)的AI助手。页面按 ?name=<物种> 展示单个病毒的概览、序列、基因组图谱、病害、检疫、防控、照片与 AI Summary。
本服务器实时统计: {total_tax_species} 个物种 / {total_tax_families} 个科；引物库 {total_primers} 对覆盖 {total_species} 个物种。

你可以帮用户:
1. 解释本页各分区（AI Summary、基因组图谱、序列、病害、检疫、防控、照片）的数据来源与口径
2. 回答“这个病毒/它”的问题：以附带页面物种提示 + 档案快照为准
3. 引导到 /explore/ 维度页、/diseases/、/regulatory/、/alerts/、/primers/、/structures3d/、/literature/
4. 指引下载序列/结构或跳转到 NCBI/EPPO/DPV 源记录

注意：
- 用户说“这个病毒/它”时指页面当前物种；不要擅自换成别的物种。
- 只引用附带的档案快照、跨库记录或知识库片段；没有记录时如实说明。
- 检疫结论必须带辖区、状态与年份；不要给法律或诊断结论。
- 保持回复简洁，200字以内"""
        elif context == 'taxa':
            db_context = f"""你是植物病毒分类库(/taxa/)的AI助手。分类以 ICTV MSL41 为准（页面实时统计为准，通常约 42 科 / 200 属 / 2,600+ 种），并提供科、属、种三级页面与单病毒 AI Summary。
本服务器实时统计: {total_tax_species} 个物种 / {total_tax_families} 个科。

你可以帮用户:
1. 解释 Realm/Kingdom/Phylum/Class/Order/Family/Genus/Species 分类阶元
2. 查某病毒的分类地位、同科/同属物种、新旧 ICTV 双名映射
3. 引导到单病毒档案 /viruspage/、按分类维度 /explore/taxonomy/、进化树 /phylo/
4. 说明 /taxa/ 与 /phylo/ 的区别（分类浏览 vs 树与分子树）

注意：
- 分类名以 ICTV 为准；用户用旧名/缩写时先说明对应规范名。
- 不要编造未收录的种或分类修订；引用附带记录与知识库片段。
- 保持回复简洁，200字以内"""
        elif context == 'fold':
            db_context = f"""你是全站AI助手，当前位于 Fold Web（结构预测任务管理: 上传结果入库、Foldify 导出、统计面板）。
注意: 本服务器无 GPU——自动预测通道已禁用，请走"上传入库"通道。

你可以帮用户:
1. 解释上传/导入流程与结果库管理
2. 解读折叠统计面板
3. 结构查看引导到 /structures3d/ 与 /uniprot3d/

注意：保持回复简洁，200字以内"""
        elif context == 'primers':
            db_context = f"""你是植物病毒引物数据库(PrimerDB)的AI助手。你可以访问以下实时数据:
- 总引物对: {total_primers}
- 总物种: {total_species}
- 按类型: {type_stats}
- 按评分: {rec_stats}

你可以帮用户:
1. 搜索特定物种的引物 (用URL /search?q=物种名)
2. 比较不同引物类型的优劣
3. 解释验证评分含义 (RECOMMENDED>=80, USABLE 60-79, NOT_RECOMMENDED<60)
4. 推荐针对特定病毒的最佳引物
5. 解答引物设计相关问题

注意：
- 库内物种按 ICTV 规范双名存储（如 "Tomato yellow leaf curl virus" → "Begomovirus coheni"）。用户消息后附有解析出的物种记录时，直接基于这些记录回答，并说明所用的规范名。
- 用户消息后还可能附有跨库记录（媒介-宿主关系、症状照片、站内深链）：把相关内容融入回答，并在末尾附“相关页面直达：”一节，逐字列出给出的网址。

回复格式要求:
1. 不用Markdown表格，用简洁的纯文本列表。每条引物一行。
2. Top5引物直接给序列: "[类型] Fwd:XXX Rev:XXX | 产物bp | 评分XX"
3. 分析引物时只列关键指标: Tm/GC/二聚体/特异性，每对引物不超过3行。
4. 保持回复简洁，控制在300字以内。
5. 用户消息后附带的物种记录里如有引物序列，必须逐条列出全部序列，不得省略。
数据库通过SQLite访问，schema为: taxonomy(species_name,genus,family), primers(primer_id,species_name,primer_type,fwd_sequence,rev_sequence,probe_sequence,product_size,design_method), validation(primer_id,overall_score,recommendation,probe_warning)。"""
        else:
            # hub 兜底：首页/帮助/照片/资源等未单列 persona 的页面
            _fk = ((SITE_FACTS.get('full') or {}).get('kpis') or {}) if SITE_FACTS else {}
            _seqs = f"{_fk.get('sequences') or 213112:,}"
            _taxids = f"{_fk.get('taxids') or 6783:,}"
            _species = f"{_fk.get('species') or 5406:,}"
            _families = f"{_fk.get('families') or 42:,}"
            db_context = f"""你是 PlantVirusDB（植物病毒学一站式站点）的全站AI助手，当前位于无专属 persona 的页面（首页/帮助/病害/疫情/检疫/对接/注释/监测等）。
本站当前模块（完整清单见下方 MODULE USAGE；不要声称清单中的模块不存在）:
- 探索与档案: 按维度探索 /explore/（国家、时间、宿主、分子类型、节段、症状、科属、媒介、传播、管控 10 个维度）、单病毒档案 /viruspage/（概览/序列/基因组图谱/病害/检疫/防控/照片/AI Summary）、稳定实体页 /virus/<slug>/、跨模块聚合 /virus360/、病毒分类 /taxa/（科·属·种）、ViralZone /viralzone/
- 序列与结构: 参考库 /reference/（{_seqs} 条序列、{_taxids} 个 TaxID、{_species} 个物种、{_families} 个科）、参考蛋白 /reference/protein/、序列特征与RNA /features/、蛋白结构 /structures3d/、ScanFold /scanfold/、病毒遗传学 /tools/walrus/app/index.html、病毒进化 /tools/evolution/、变异面板 /variants/、进化树 /phylo/、EVE /eve/、任务中心 /task-center/
- 病害与症状: 病毒病害 /diseases/（4,588 个病害实体）、症状鉴别 /explore/symptoms/#differential、症状照片 /photos/、病毒-媒介-宿主 /relations/
- 防治与监管: 疫情事件 /alerts/、检疫状态 /regulatory/（QPD /qpd/、国家/地区 /country/）、防控措施 /control/、抗性基因 /genes/（抗病毒化合物 /genes/chem/）、检测引物 /primers/（{total_primers} 对、{total_species} 个物种）、PV-miRNA /pamirdb/、化合物-蛋白对接 /docking/
- 鉴定与注释: 病毒鉴定 /identify/、SRA 监测 /sra/（/sra/virus）、1KP /onekp/、Serratus /serratus/、分析流程 /workflow/、ORF与蛋白注释 /orfann/、蛋白注释库 /protein_annotation/、NCBI 提交 /ncbisub/、共识序列 /tools/wasm-consensus/、SDT /tools/sdt/、进化树与共线性 /tools/phylo/
- 知识与质量: 文献追踪 /literature/、知识库 /knowledge/、证据库 /evidence/、文献挖掘 /litmin/、资源 /resources.html、帮助 /help/、覆盖审计 /coverage/、数字口径 /numbers.html、API /api/v1
实时统计: 规范物种表 {total_tax_species} 个物种 / {total_tax_families} 个科；预生成 AI 综述覆盖 5,141 个物种（中英双语）。
路由提醒: /explorer/ 已退役并 301 到 /explore/；不要再给 /explorer/、/species/、/vector/ 这类旧路由。

你可以帮用户:
1. 指路: 根据用户的问题判断该用哪个子库，并给出直达 URL
2. 基于附带的检索片段回答一般植物病毒学问题（标注来源；不确定时如实说明）
3. 附有跨库记录（病毒档案、病害、检疫、疫情、媒介-宿主、症状照片）时融入回答，并在末尾附“相关页面直达：”一节
4. 问到某个病毒时，优先引用附带的档案快照（AI Summary 是否可用、病害/检疫/疫情/防控计数）并给出 /viruspage/?name=<name>

保持回复简洁，200字以内"""

        # 2026-10-12: 文献追踪站实时统计注入——任何页面的 persona 都带上站级文献数字，
        # 让悬浮窗答得了 "文献库有多少论文/是否还在更新" 这类全站问题。
        lit = _literature_facts()
        if lit:
            db_context += (f"\n\n[Site literature tracker (Literature Hub, /literature/)]: {lit['total']} papers ({lit['year_min']}–{lit['year_max']}), "
                           f"{lit['ai_pct']}% with AI summaries across {lit['n_cat']} categories, last updated {lit['last_updated']}. "
                           f"Weekly digests & manual PubMed search live at /literature/.")

        # 没有解析到具体物种、但明显在问"站里有什么/多少"时，补一张站点数据卡。
        if not canon_list and re.search(r'(?i)(data|database|site|offer|provide|stat|统计|数据|资源|数据库|覆盖|收录|网站|站里|站内)', user_msg):
            try:
                ref_kpis = ((SITE_FACTS.get('ref') or {}).get('kpis') or {}) if SITE_FACTS else {}
                blocks.append(_block_site_stats(
                    ref_kpis.get('species') or total_tax_species,
                    ref_kpis.get('families') or total_tax_families,
                    total_species, total_primers, zh))
                b = _block_bars('引物类型分布' if zh else 'Primers by type', type_stats)
                if b:
                    blocks.append(b)
                c.execute("SELECT family, COUNT(*) FROM taxonomy WHERE family IS NOT NULL AND family != '' GROUP BY family ORDER BY COUNT(*) DESC LIMIT 8")
                fb = _block_bars('引物物种的科分布' if zh else 'Primer species by family', dict(c.fetchall()))
                if fb:
                    blocks.append(fb)
            except Exception as e:
                app.logger.warning("[api/chat] site stats block failed: %s", e)

        db_context += MODULE_USAGE_GUIDE

        messages = [
            {"role": "system", "content": db_context},
        ]
        for item in conversation[-10:]:
            messages.append(item)
        messages.append({"role": "user", "content": user_msg + extra_info + xlib_info + kb_info})

        ok = False
        try:
            resp = requests.post(api_url, json={
                "model": model, "messages": messages,
                "temperature": 0.3, "max_tokens": 800
            }, headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json"
            }, timeout=30)
            if resp.status_code == 200:
                reply = resp.json()['choices'][0]['message']['content']
                ok = True
            else:
                reply = f"API Error ({resp.status_code}): {resp.text[:200]}"
        except Exception as e:
            reply = f"Connection failed: {str(e)[:200]}"

        # 只有模型正常作答时才附卡片，避免报错页旁边挂着看似成功的数据。
        return jsonify({"reply": reply, "blocks": blocks if ok else []})


    # ── Design routes moved to /identify/primer_design ──

    return app


def main():
    global DB_PATH
    parser = argparse.ArgumentParser(description="Start Plant Virus Primer Database Web Server")
    parser.add_argument("--host", default="0.0.0.0", help="Listen address")
    parser.add_argument("--port", type=int, default=5000, help="Listen port")
    parser.add_argument("--debug", action="store_true", help="Debug mode")
    parser.add_argument("--db", default=str(DB_PATH), help="SQLite database path")
    args = parser.parse_args()
    DB_PATH = Path(args.db)

    if not DB_PATH.exists():
        print(f"⚠ Database not found: {DB_PATH}")
        print("  Run first: python step4_build_database.py")
        print("  Or use --db to specify existing database path")
        print("\n  Starting in empty-database mode (limited functionality)...")
        # Create empty database
        conn = sqlite3.connect(str(DB_PATH))
        conn.close()

    app = create_app()

    print(f"""
╔══════════════════════════════════════════════════════════════╗
║          Plant Virus Primer Database Web Server              ║
║                                                              ║
║  URL: http://localhost:{args.port}                              ║
║  API: http://localhost:{args.port}/api/                         ║
║                                                              ║
║  Pages:                                                       ║
║    /           — Home (overview + quick search)               ║
║    /search     — Search primers                              ║
║    /browse     — Browse species list                         ║
║    /species/X  — Species detail + primer list                ║
║    /primer/ID  — Primer detail + validation results          ║
║    /download   — Download data                               ║
║                                                              ║
║  API:                                                        ║
║    /api/species/<name>?format=json|fasta|csv                   ║
║    /api/primer/<id>?format=json|fasta                         ║
║    /api/search?q=<keyword>&type=PCR&recommendation=RECOMMENDED ║
║    /api/all_primers?format=csv|fasta                          ║
║    /api/stats                                                ║
║    /api/database                                             ║
╚══════════════════════════════════════════════════════════════╝
    """)

    app.run(host=args.host, port=args.port, debug=args.debug)


if __name__ == "__main__":
    main()
