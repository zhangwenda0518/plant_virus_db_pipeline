#!/usr/bin/env python3
"""
Step 5: 植物病毒引物数据库 Web 界面
========================================================================
基于 Flask 的 Web 应用，提供:

  功能:
    1. 首页 — 数据库概览 + 快速搜索
    2. 搜索页 — 按物种/属/科/类型/评分搜索引物
    3. 物种详情页 — 某物种的所有引物 (含验证信息)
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

sys.path.insert(0, "/opt/plant_virus_db")
import pvdb_sso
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


def _build_species_aliases():
    global SPECIES_ALIASES
    if SPECIES_ALIASES is None:
        aliases = {}
        for row in NAME_MAP.values():
            canon = (row.get('ICTV_Name') or '').strip()
            if not canon:
                continue
            for v in (canon, (row.get('Common_Name') or '').strip(),
                      (row.get('Abbreviation') or '').strip()):
                key = v.lower()
                if len(key) < 3:
                    continue
                lst = aliases.setdefault(key, [])
                if canon not in lst:
                    lst.append(canon)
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
    return found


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

        if fam:
            idx = _cached_module('eve', _load_eve)
            e = (idx or {}).get(fam.lower())
            if e:
                fields.append({'label': 'EVE' if zh else 'EVE', 'value': f"{e['loci']:,} loci"})
                tops = ', '.join(f"{n} {v:,}" for n, v in (e.get('top') or [])[:3])
                lines.append(f"- Plant EVE: {e['loci']:,} loci in {e['name']} across "
                             f"{e['host_families']} host families" + (f"; top hosts: {tops}" if tops else ""))
                add_link('Plant EVE', '植物 EVE', '/eve/')

            idx = _cached_module('phylo', _load_phylo)
            e = (idx or {}).get(fam.lower())
            if e:
                fields.append({'label': 'Phylogeny' if zh else 'Phylogeny',
                               'value': f"{e['nTrees']} tree(s)"})
                lines.append(f"- Phylogeny: {e['nTrees']} official ML tree(s) for {e['name']}; "
                             f"page /phylo/molecular/families/")
                add_link('Family trees', '科级树', '/phylo/molecular/families/')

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


# Design service imports
try:
    from primer_design_service import DesignJobManager
    DESIGN_SERVICE_AVAILABLE = True
except ImportError:
    DESIGN_SERVICE_AVAILABLE = False

# Flask 可能未安装
try:
    from flask import Flask, request, jsonify, render_template_string, g, send_file
    FLASK_AVAILABLE = True
except ImportError:
    FLASK_AVAILABLE = False


# ======================================================================
# HTML 模板 (内嵌, 无需外部模板文件)
# ======================================================================

BASE_TEMPLATE = '''<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{% block title %}植物病毒引物数据库{% endblock %}</title>
    <meta name="description" content="{{ meta_description|default('植物病毒引物数据库：83,830 对 PCR/qPCR/简并/平铺植物病毒引物，覆盖 4,789 种病毒；Primer3/varVAMP/Olivar 设计，提供 REST API。', true) }}">
    {% if canonical_url %}<link rel="canonical" href="{{ canonical_url }}">{% endif %}
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css" rel="stylesheet">
    <link href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.10.0/font/bootstrap-icons.css" rel="stylesheet">
    <style>
        body { background-color: #f8f9fa; }
        .navbar-brand { font-weight: bold; }
        .primer-seq { font-family: 'Courier New', monospace; font-size: 14px;
                      background: #e9ecef; padding: 4px 8px; border-radius: 4px;
                      word-break: break-all; }
        .score-badge { font-weight: bold; }
        .card-stat { text-align: center; padding: 20px; }
        .card-stat .number { font-size: 2.5em; font-weight: bold; }
        .recommended { color: #198754; }
        .usable { color: #ffc107; }
        .caution { color: #fd7e14; }
        .not-recommended { color: #dc3545; }
        .search-highlight { background-color: #fff3cd; }
        .table-primer td { vertical-align: middle; }
        .copy-btn { cursor: pointer; font-size: 12px; }
        .probe-seq { font-family: 'Courier New', monospace; font-size: 13px;
                     background: #d1ecf1; padding: 3px 6px; border-radius: 4px; }
    </style>
</head>
<body>
<script src="/lib/site-nav.js?v=14"></script>
    

    <div class="container">
        {% block content %}{% endblock %}
    </div>

    <footer class="bg-dark text-white mt-5 py-3">
        <div class="container text-center">
            <small>Plant Virus Primer Database &copy; {{ year }}
            &nbsp;|&nbsp; Powered by AutoPVPrimer + Primer3 + varVAMP
            &nbsp;|&nbsp; <a href="/api/" class="text-white-50">API</a></small>
        </div>
    </footer>

    <script src="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/js/bootstrap.bundle.min.js"></script>
    <script>
        function copyToClipboard(text) {
            navigator.clipboard.writeText(text).then(function() {
                alert('已复制!');
            });
        }
    </script>
    {% block scripts %}{% endblock %}
    <!-- AI Chat -->
    <script src="/lib/ai-assistant.js?v=11" data-context="primers" defer></script>
    <script src="/reference/i18n.js"></script>
    <script>PVDB_i18n.init({navSelector:'nav.navbar,.navbar'});</script>
</body>
</html>
'''


INDEX_TEMPLATE = BASE_TEMPLATE.replace('{% block content %}{% endblock %}', '''{% block content %}
<div class="row mt-4">
    <div class="col-12">
        <div class="p-5 mb-4 bg-success text-white rounded">
            <h1><i class="bi-virus2"></i> 植物病毒引物数据库</h1>
            <p class="lead">
                为 {{ species_count }} 种植物病毒设计了 {{ primer_count }} 对 PCR/qPCR 引物，
                覆盖植物病毒主要科属，支持保守区检测、简并引物和多重平铺扩增。
            </p>
            <form action="/search" method="GET" class="row g-2">
                <div class="col-md-8">
                    <input type="text" name="q" class="form-control form-control-lg"
                           placeholder="输入病毒名称搜索... (例如: Tobacco Mosaic Virus, Potyvirus)">
                </div>
                <div class="col-md-4">
                    <button type="submit" class="btn btn-light btn-lg w-100">
                        <i class="bi-search"></i> 搜索引物
                    </button>
                </div>
            </form>
        </div>
    </div>
</div>

<div class="row g-4 mb-4">
    <div class="col-md-3"><div class="card card-stat bg-white">
            <div class="number text-warning">{{ families_count }}</div>
            <div class="text-muted">病毒科</div>
        </div>
    </div>
    <div class="col-md-3"><div class="card card-stat bg-white">
            <div class="number text-primary">{{ species_count }}</div>
            <div class="text-muted">病毒物种</div>
        </div>
    </div>
    <div class="col-md-3"><div class="card card-stat bg-white">
            <div class="number text-success">{{ primer_count }}</div>
            <div class="text-muted">引物对</div>
        </div>
    </div>
    <div class="col-md-3"><div class="card card-stat bg-white">
            <div class="number text-info">{{ recommended_count }}</div>
            <div class="text-muted">推荐引物</div>
        </div>
    </div>
    <div class="col-12 mt-2">
      <div class="d-flex align-items-center gap-2 flex-wrap" style="font-size:13px;color:#5d6b7a">
        <span class="fw-bold">TILED 口径</span>
        <button class="btn btn-sm btn-outline-primary til-btn" data-n="{{ tiled_pairs }}">候选组合</button>
        <button class="btn btn-sm btn-outline-secondary til-btn" data-n="{{ tiled_oligos }}">不同寡核苷酸</button>
        <button class="btn btn-sm btn-outline-secondary til-btn" data-n="{{ tiled_tiles }}">每窗口一对</button>
        <b id="til-num" style="font-size:16px;color:#1a5276">{{ tiled_pairs }}</b>
      </div>
    </div>
    <script>
    (function(){
      var n=document.getElementById('til-num');
      if(!n) return;
      n.textContent=Number(n.textContent).toLocaleString();
      document.querySelectorAll('.til-btn').forEach(function(b){
        b.addEventListener('click',function(){
          document.querySelectorAll('.til-btn').forEach(function(x){
            x.classList.remove('btn-outline-primary'); x.classList.add('btn-outline-secondary');});
          b.classList.remove('btn-outline-secondary'); b.classList.add('btn-outline-primary');
          n.textContent=Number(b.dataset.n).toLocaleString();
        });
      });
    })();
    </script>

<div class="row mt-3">
    <div class="col-md-8">
        <div class="card mb-4">
            <div class="card-header fw-bold"><i class="bi-lightning"></i> 快速入口</div>
            <div class="card-body">
                <div class="row">
                <div class="col-md-4"><h6>按引物类型</h6>
                    <a href="/search?type=PCR" class="btn btn-outline-primary btn-sm d-block mb-1">PCR 常规检测</a>
                    <a href="/search?type=qPCR" class="btn btn-outline-info btn-sm d-block mb-1">qPCR 荧光定量</a>
                    <a href="/search?type=DEGENERATE" class="btn btn-outline-warning btn-sm d-block mb-1">简并引物</a>
                    <a href="/search?type=TILED" class="btn btn-outline-secondary btn-sm d-block mb-1">全基因组平铺</a>
                    <a href="/lamp" class="btn btn-outline-success btn-sm d-block">LAMP 六引物组 ({{ lamp_count }})</a></div>
                <div class="col-md-4"><h6>按评分</h6>
                    <a href="/search?recommendation=RECOMMENDED" class="btn btn-outline-success btn-sm d-block mb-1">推荐使用 (>=80分)</a>
                    <a href="/search?recommendation=USABLE" class="btn btn-outline-warning btn-sm d-block">可用 (60-79分)</a></div>
                <div class="col-md-4"><h6>数据下载</h6>
                    <a href="/download" class="btn btn-outline-dark btn-sm d-block mb-1">下载页面</a>
                    <a href="/api/all_primers?format=csv" class="btn btn-outline-dark btn-sm d-block">导出全部 CSV</a></div>
                </div>
            </div>
        </div>
    </div>
    <div class="col-md-4">
        <div class="card mb-4">
            <div class="card-header fw-bold"><i class="bi-bar-chart"></i> 引物类型分布</div>
            <div class="card-body">
                {# type_counts 由后端 SELECT primer_type, COUNT(*) ... GROUP BY 预聚合传入，避免每次渲染遍历 8 万行 #}
                {% set type_counts = type_counts|default({'PCR':0,'qPCR':0,'DEGENERATE':0,'TILED':0}) %}
                {% set max_count = [type_counts.values()|max, 1]|max %}
                {% for t in ['PCR','qPCR','DEGENERATE','TILED'] %}
                {% set c = type_counts.get(t,0) %}
                <div style="display:flex;align-items:center;margin:6px 0">
                  <span style="width:85px;font-size:11px">{{t}}</span>
                  <div style="flex:1;height:18px;background:#e9ecef;border-radius:3px;overflow:hidden">
                    <div style="height:100%;width:{{ (c/max_count*100)|int }}%;min-width:{{ '0' if c==0 else '8' }}px;background:{{ '#2b8a3e' if t=='PCR' else '#1971c2' if t=='qPCR' else '#e8590c' if t=='DEGENERATE' else '#6741d9' }};border-radius:3px;display:flex;align-items:center;padding-left:4px;font-size:10px;color:white">{{c if c>0 else ''}}</div>
                  </div>
                  <span style="width:35px;text-align:right;font-size:11px;margin-left:4px">{{c}}</span>
                </div>
                {% endfor %}
            </div>
        </div>
    </div>
</div>

<div class="card mb-4 mt-3">
    <div class="card-header fw-bold"><i class="bi-trophy"></i> 各类型评分最高物种 TOP5</div>
    <div class="card-body">
        <div class="row">
        {% set type_names = {'PCR':'PCR 常规检测','qPCR':'qPCR 荧光定量','DEGENERATE':'简并引物','TILED':'全基因组平铺'} %}
        {% set type_colors = {'PCR':'#2b8a3e','qPCR':'#1971c2','DEGENERATE':'#e8590c','TILED':'#6741d9'} %}
        {% for t in ['PCR','qPCR','DEGENERATE','TILED'] %}
        <div class="col-md-3 mb-3">
            <div style="border-left:3px solid {{type_colors[t]}};padding-left:8px">
                <h6 style="color:{{type_colors[t]}}">{{type_names[t]}}</h6>
                {% for row in top_by_type.get(t,[]) %}
                <div style="font-size:12px;margin:3px 0;display:flex;justify-content:space-between">
                    <a href="/species/{{row.species_name|urlencode}}" style="max-width:140px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;display:inline-block" title="{{row.species_name}}">{{row.species_name}}</a>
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
<h2 class="mt-4"><i class="bi-search"></i> 搜索引物</h2>

<form action="/search" method="GET" class="row g-3 mb-4 bg-light p-3 rounded">
    <div class="col-md-4">
        <label class="form-label">病毒名称/物种</label>
        <input type="text" name="q" class="form-control" value="{{ query or '' }}"
               placeholder="输入物种名、属名或科名">
    </div>
    <div class="col-md-2">
        <label class="form-label">引物类型</label>
        <select name="type" id="typeSelect" onchange="filterMethods()" class="form-select">
            <option value="">全部</option>
            {% for t in ['PCR', 'qPCR', 'DEGENERATE', 'TILED'] %}
            <option value="{{ t }}" {% if type_filter == t %}selected{% endif %}>{{ t }}</option>
            {% endfor %}
        </select>
    </div>
    <div class="col-md-2">
        <label class="form-label">设计工具</label>
        <select name="method" id="methodSelect" class="form-select">
            <option value="">全部</option>
            {% for m in ['Primer3','Simple_Thermo','Primer3_qPCR','IUPAC_Degenerate','varVAMP','Olivar','varVAMP_tiled','PrimerForge'] %}
            <option value="{{ m }}" {% if method_filter == m %}selected{% endif %}>{{ m }}</option>
            {% endfor %}
        </select>
    </div>
    <div class="col-md-2">
        <label class="form-label">推荐级别</label>
        <select name="recommendation" class="form-select">
            <option value="">全部</option>
            {% for r in ['RECOMMENDED', 'USABLE', 'CAUTION', 'NOT_RECOMMENDED'] %}
            <option value="{{ r }}" {% if rec_filter == r %}selected{% endif %}>{{ r }}</option>
            {% endfor %}
        </select>
    </div>
    <div class="col-md-2 d-flex align-items-end">
        <button type="submit" class="btn btn-primary w-100">
            <i class="bi-search"></i> 搜索
        </button>
    </div>
</form>

{% if results %}
<div class="alert alert-info">
    找到 <strong>{{ total }}</strong> 对引物 (显示前 {{ results|length }} 对)
</div>

<div class="table-responsive">
<table class="table table-hover table-primer">
    <thead class="table-dark">
        <tr>
            <th>物种</th>
            <th>类型</th>
            <th>正向引物 (5'→3')</th>
            <th>反向引物 (5'→3')</th>
            <th>产物</th>
            <th>评分</th>
            <th>操作</th>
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
            <button class="copy-btn btn btn-sm btn-outline-secondary" onclick="copyToClipboard('{{ r.fwd_sequence }}')" title="复制">📋</button>
        </td>
        <td><span class="primer-seq">{{ r.rev_sequence }}</span>
            <button class="copy-btn btn btn-sm btn-outline-secondary" onclick="copyToClipboard('{{ r.rev_sequence }}')" title="复制">📋</button>
        </td>
        <td>{{ r.product_size }}bp</td>
        <td>
            <span class="score-badge {{ 'recommended' if r.recommendation in ('RECOMMENDED','PASS') else 'usable' if r.recommendation=='USABLE' else 'not-recommended' }}">
                {{ "%.0f"|format(r.overall_score or 0) }}
            </span>
        </td>
        <td>
            <a href="/primer/{{ r.primer_id }}" class="btn btn-sm btn-outline-primary">详情</a>
            <a href="/api/primer/{{ r.primer_id }}?format=fasta" class="btn btn-sm btn-outline-success">FASTA</a>
        </td>
    </tr>
    {% endfor %}
    </tbody>
</table>
</div>
{% elif query or type_filter %}
<div class="alert alert-warning">未找到匹配的引物</div>
{% endif %}
<script>
var methodGroups = {Primer3:'PCR',Simple_Thermo:'PCR',Primer3_qPCR:'qPCR',IUPAC_Degenerate:'DEGENERATE',varVAMP:'DEGENERATE',Olivar:'TILED',varVAMP_tiled:'TILED',PrimerForge:'TILED'};
(function(){
  var opts = document.getElementById('methodSelect').options;
  for (var i = 0; i < opts.length; i++) {
    if (opts[i].value) opts[i].setAttribute('data-type', methodGroups[opts[i].value] || '');
  }
  // 页面加载时根据当前 type 过滤, 但保留已有的 method 选中值
  filterMethods(false);
})();
function filterMethods(resetVal) {
  var t = document.getElementById('typeSelect').value;
  var sel = document.getElementById('methodSelect');
  if (resetVal !== false) sel.value = '';  // 用户切换类型时才重置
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
    <div class="p-4 mb-4 bg-success text-white rounded">
      <h1><i class="bi-thermometer-half"></i> LAMP 六引物组</h1>
      <p class="lead mb-2">
        {{ n_sets }} 套六引物组 / {{ n_species }} 种病毒；
        其中 {{ n_with_lf }} 套带 LF/LB 环引物。
        设计目标为保守区，坐标为共识序列 1 基起点。
      </p>
      <form action="/lamp" method="GET" class="row g-2">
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

<div class="card mb-4">
  <div class="card-body">
    <div class="d-flex justify-content-between align-items-center mb-2">
      <h5 class="mb-0">按物种浏览（{{ species_rows|length }} 种）</h5>
      <div>
        <a class="btn btn-sm btn-outline-dark"
           href="/api/all_primers?type=LAMP&format=fasta">下载全部 LAMP FASTA</a>
        <a class="btn btn-sm btn-outline-dark"
           href="/api/all_primers?type=LAMP&format=csv">下载 CSV</a>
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
          <td><a href="/species/{{ r.species_name|urlencode }}#lamp"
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


SPECIES_TEMPLATE = BASE_TEMPLATE.replace('{% block content %}{% endblock %}', '''{% block content %}
<h2 class="mt-4"><i class="bi-virus"></i> {{ species }}</h2>
<p class="text-muted">
    {% if taxonomy.genus %}属: <strong>{{ taxonomy.genus }}</strong> |{% endif %}
    {% if taxonomy.family %}科: <strong>{{ taxonomy.family }}</strong> |{% endif %}
    优先级: <span class="badge bg-{{ 'danger' if taxonomy.priority=='HIGH' else 'warning' if taxonomy.priority=='MEDIUM' else 'secondary' }}">{{ taxonomy.priority }}</span>
</p>

<div class="row g-3 mb-4">
    <div class="col-md-3">
        <div class="card text-center"><div class="card-body">
            <h3 class="text-primary">{{ primers|length if primers else 0 }}</h3>
            <small class="text-muted">引物对</small>
        </div></div>
    </div>
    <div class="col-md-3">
        <div class="card text-center"><div class="card-body">
            <h3 class="text-success">{{ recommended_count }}</h3>
            <small class="text-muted">推荐引物</small>
        </div></div>
    </div>
    {% if est_genome_len > 0 %}
    <div class="col-md-3">
        <div class="card text-center"><div class="card-body">
            <h3 class="text-info">{{ est_genome_len }}</h3>
            <small class="text-muted">基因组长度 (bp)</small>
        </div></div>
    </div>
    {% endif %}
</div>

{% if est_genome_len > 0 %}
<div class="card mb-3"><div class="card-body">
    <h5>基因组引物覆盖图 ({{ est_genome_len }} bp)</h5>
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
        {# 类病毒环状拼接越界修正: 取模映射回真实基因组坐标 #}
        {% set fp = raw_fp % est_genome_len if est_genome_len > 0 else raw_fp %}
        {% set rp_diff = raw_rp - raw_fp %}
        {% set rp = fp + rp_diff %}
        {% if rp > fp %}
        {% set left_pct = [fp / est_genome_len * 100, 95] | min %}
        {% set width_pct = [rp_diff / est_genome_len * 100, 100 - left_pct] | min %}
        {% set primer_w = (p.fwd_sequence|length or 21) / est_genome_len * 100 %}
        {% set rev_w = (p.rev_sequence|length or 21) / est_genome_len * 100 %}
        {% set top_y = loop.index0 * 14 + 2 %}
        <a href="/primer/{{p.primer_id}}" style="text-decoration:none" title="Pair {{p.pair_id}} | {{t}} | {{fp|int}}-{{rp|int}} ({{(rp-fp)|int}}bp) | Score: {{'%.0f'|format(p.overall_score or 0)}}">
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
    </div></div>
</div></div>
{% endif %}

<div class="btn-group mb-3">
    <a href="/api/species/{{ species | urlencode }}?format=fasta" class="btn btn-success">
        <i class="bi-download"></i> 导出 FASTA
    </a>
    <a href="/api/species/{{ species | urlencode }}?format=csv" class="btn btn-primary">
        <i class="bi-download"></i> 导出 CSV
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
  <h5><i class="bi-puzzle"></i> 平铺方案 ({{ tiled_by_method|length }} 组)</h5>
  {% for m, plist in tiled_by_method.items() %}
  <div style="border-left:3px solid #6741d9;padding-left:10px;margin-bottom:12px">
    <strong>{{ m }}</strong>: {{ plist|length }} 扩增子
    {% set bp = namespace(v=0) %}{% for p in plist %}{% set bp.v = bp.v + (p.product_size or 0) %}{% endfor %}
    | 覆盖 {{ bp.v }} bp
    {% if est_genome_len > 0 %}| {{ "%.0f"|format(bp.v / est_genome_len * 100) }}% 基因组{% endif %}
    | 平均 {{ "%.0f"|format(bp.v / plist|length) if plist else '-' }} bp
    {% set best = plist|selectattr('overall_score')|map(attribute='overall_score')|list %}
    {% if best %}| 评分 {{ "%.0f"|format(best|sum / best|length) }}{% endif %}
  </div>
  {% endfor %}
</div></div>
{% endif %}
<div class="table-responsive">
<table class="table table-hover"><thead class="table-dark"><tr>
  <th onclick="sortCol(0)"># ▼</th><th onclick="sortCol(1)">类型 ▼</th><th>正向引物</th><th>反向引物</th>
  <th>探针</th><th onclick="sortCol(5)">位置 ▼</th><th onclick="sortColNum(6)">bp ▼</th><th onclick="sortColNum(7)">GC% ▼</th><th onclick="sortColNum(8)">评分 ▼</th><th>详情</th>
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
    <td><a href="/primer/{{ p.primer_id }}" class="btn btn-sm btn-outline-primary">详情</a></td>
  </tr>
  {% endif %}
{% endfor %}
</tbody></table></div></div>
{% endfor %}

{% if lamp_sets %}
<div class="tab-panel" id="tab-LAMP">
  <div class="card"><div class="card-body">
    <h5><i class="bi-thermometer-half"></i> LAMP 六引物组（{{ lamp_sets|length }} 套）</h5>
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
              <td style="font-family:Consolas,monospace">
                <span title="{{ seq }}">{{ seq }}</span>
                <button class="btn btn-sm btn-link p-0 ms-1"
                        onclick="copyToClipboard('{{ seq }}')">复制</button>
              </td>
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
          <tr>
            <td><b>FIP</b></td>
            <td style="font-family:Consolas,monospace">{{ s.fip_seq }}</td>
            <td>-</td><td>{{ "%.1f"|format(s.fip_tm or 0) }}</td><td>-</td><td>-</td>
          </tr>
          <tr>
            <td><b>BIP</b></td>
            <td style="font-family:Consolas,monospace">{{ s.bip_seq }}</td>
            <td>-</td><td>{{ "%.1f"|format(s.bip_tm or 0) }}</td><td>-</td><td>-</td>
          </tr>
          </tbody>
        </table>
      </div>
    </details>
    {% endfor %}
    <a class="btn btn-sm btn-outline-dark"
       href="/api/all_primers?type=LAMP&format=fasta&species={{ species|urlencode }}">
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
// 从 /lamp 页跳转过来时直接打开 LAMP 标签
if (location.hash === '#lamp') {
  var lb = document.getElementById('tab-LAMP');
  if (lb) { try { switchTab('LAMP'); } catch (e) {} }
}
</script>
{% else %}
<div class="alert alert-warning">该物种暂无引物数据。请先运行引物设计流程。</div>
{% endif %}
{% endblock %}''')


PRIMER_DETAIL_TEMPLATE = BASE_TEMPLATE.replace('{% block content %}{% endblock %}', '''{% block content %}
<h2 class="mt-4"><i class="bi-eye"></i> 引物详情</h2>

<div class="row">
    <div class="col-md-8">
        <div class="card mb-3">
            <div class="card-header fw-bold">基本信息</div>
            <div class="card-body">
                <table class="table table-sm">
                    <tr><td width="150"><strong>物种</strong></td><td><a href="/species/{{ p.species_name | urlencode }}">{{ p.species_name }}</a></td></tr>
                    <tr><td><strong>引物类型</strong></td><td><span class="badge bg-primary">{{ p.primer_type }}</span></td></tr>
                    <tr><td><strong>对号</strong></td><td>#{{ p.pair_id }}</td></tr>
                    <tr><td><strong>设计方法</strong></td><td>{{ p.design_method or 'N/A' }}</td></tr>
                    <tr><td><strong>基因组大小</strong></td><td>{{ genome_len }} bp</td></tr>
                    {% if (p.fwd_position or 0) > 0 and (p.rev_position or 0) > (p.fwd_position or 0) %}
                    <tr><td><strong>引物位置</strong></td><td>Fwd: {{ p.fwd_position }} &mdash; Rev: {{ p.rev_position }}</td></tr>
                    {% endif %}
                    <tr><td><strong>产物大小</strong></td><td>{{ p.product_size }} bp</td></tr>
                </table>
            </div>
        </div>

        {% if genome_len > 0 and ((p.fwd_position or 0) > 0 or (p.product_size or 0) > 0) %}
        <div class="card mb-3">
            <div class="card-header fw-bold">基因组位置</div>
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
                    <span><span style="color:#1971c2">&#9632;</span> 扩增子</span>
                    <span><span style="color:#e03131">&#9632;</span> Rev</span>
                </div>
            </div>
        </div>
        {% endif %}

        <div class="card mb-3">
            <div class="card-header fw-bold">引物序列</div>
            <div class="card-body">
                <h6>正向引物 (Forward, 5'→3')</h6>
                <div class="primer-seq p-3 mb-3">{{ p.fwd_sequence }} <button class="copy-btn btn btn-sm btn-outline-secondary float-end" onclick="copyToClipboard('{{ p.fwd_sequence }}')">复制</button></div>
                <div class="row">
                    <div class="col">长度: {{ p.fwd_sequence|length }}bp</div>
                    <div class="col">Tm: {{ "%.1f"|format(p.fwd_tm or 0) }}°C</div>
                    <div class="col">GC: {{ "%.1f"|format(p.gc_fwd or 0) }}%</div>
                </div>

                <hr>

                <h6>反向引物 (Reverse, 5'→3')</h6>
                <div class="primer-seq p-3 mb-3">{{ p.rev_sequence }} <button class="copy-btn btn btn-sm btn-outline-secondary float-end" onclick="copyToClipboard('{{ p.rev_sequence }}')">复制</button></div>
                <div class="row">
                    <div class="col">长度: {{ p.rev_sequence|length }}bp</div>
                    <div class="col">Tm: {{ "%.1f"|format(p.rev_tm or 0) }}°C</div>
                    <div class="col">GC: {{ "%.1f"|format(p.gc_rev or 0) }}%</div>
                </div>

                {% if p.probe_sequence %}
                <hr>
                <h6><i class="bi bi-pin"></i> TaqMan 探针</h6>
                <div class="probe-seq p-3 mb-2">{{ p.probe_sequence }}</div>
                <small>探针 Tm: {{ "%.1f"|format(p.probe_tm or 0) }}°C</small>
                {% endif %}
            </div>
        </div>

        {% if v %}
        <div class="card mb-3">
            <div class="card-header fw-bold">验证结果</div>
            <div class="card-body">
                <h4 class="{{ 'recommended' if v.recommendation in ('RECOMMENDED','PASS') else 'usable' if v.recommendation=='USABLE' else 'text-danger' }}">
                    {{ '%.0f'|format(v.overall_score or 0) }} 分 —
                    {% if v.recommendation in ('RECOMMENDED','PASS') %}✅ 推荐使用
                    {% elif v.recommendation == 'USABLE' %}⚠️ 可用
                    {% elif v.recommendation == 'CAUTION' %}⚠️ 谨慎使用
                    {% else %}❌ 不推荐{% endif %}
                </h4>

                <h6 class="mt-3">二聚体分析</h6>
                {% set dimer_html = _dimer_viz_html(p.fwd_sequence, 'Fwd Self-Dimer') %}
                {% if dimer_html %}<div class="mb-2">{{ dimer_html | safe }}</div>{% endif %}
                {% set dimer_html = _dimer_viz_html(p.rev_sequence, 'Rev Self-Dimer') %}
                {% if dimer_html %}<div class="mb-2">{{ dimer_html | safe }}</div>{% endif %}
                <table class="table table-sm">
                    <tr><td>自身二聚体 (Fwd)</td><td>{{ _dimer_bp(p.fwd_sequence) }}bp</td></tr>
                    <tr><td>自身二聚体 (Rev)</td><td>{{ _dimer_bp(p.rev_sequence) }}bp</td></tr>
                    <tr><td>交叉二聚体</td><td>{{ _cross_dimer_bp(p.fwd_sequence, p.rev_sequence) }}bp</td></tr>
                    <tr class="{{ 'table-danger' if v.cross_dimer_3prime >= 3 else '' }}"><td><strong>3' 交叉二聚体</strong></td><td><strong>{{ v.cross_dimer_3prime }}bp</strong></td></tr>
                </table>
                {% if v.dimer_warning %}<div class="alert alert-warning">{{ v.dimer_warning }}</div>{% endif %}

                {% if v.probe_hairpin_tm or v.probe_self_dimer_dg or v.probe_fwd_dimer_dg or v.probe_rev_dimer_dg or v.probe_warning %}
                <h6 class="mt-3"><i class="bi-pin"></i> 探针验证 (qPCR)</h6>
                <table class="table table-sm">
                    {% if v.probe_hairpin_tm %}<tr><td>探针发夹 Tm</td><td>{{ "%.1f"|format(v.probe_hairpin_tm) }}°C</td></tr>{% endif %}
                    {% if v.probe_self_dimer_dg %}<tr><td>探针自二聚体 ΔG</td><td>{{ "%.1f"|format(v.probe_self_dimer_dg) }} kcal/mol</td></tr>{% endif %}
                    {% if v.probe_fwd_dimer_dg %}<tr><td>探针-Fwd 交叉二聚体</td><td>{{ "%.1f"|format(v.probe_fwd_dimer_dg) }} kcal/mol</td></tr>{% endif %}
                    {% if v.probe_rev_dimer_dg %}<tr><td>探针-Rev 交叉二聚体</td><td>{{ "%.1f"|format(v.probe_rev_dimer_dg) }} kcal/mol</td></tr>{% endif %}
                    <tr class="{{ 'table-danger' if not v.probe_tm_diff_ok else '' }}"><td>探针-引物 Tm 差</td><td>{{ '✅ 合格' if v.probe_tm_diff_ok else '❌ 不合格 (需 5-10°C)' }}</td></tr>
                </table>
                {% if v.probe_warning %}<div class="alert alert-warning small">{{ v.probe_warning }}</div>{% endif %}
                {% endif %}

                {% if (v.coverage_avg or 0) > 0 %}
                <h6 class="mt-3"><i class="bi-graph-up"></i> 覆盖度分析</h6>
                <table class="table table-sm">
                    <tr><td>Fwd 覆盖度</td><td><span class="{{ 'text-success' if (v.fwd_coverage_pct or 0) >= 90 else 'text-warning' if (v.fwd_coverage_pct or 0) >= 70 else 'text-danger' }}">{{ "%.1f"|format(v.fwd_coverage_pct or 0) }}%</span> ({{ v.coverage_total_seqs }} 条序列)</td></tr>
                    <tr><td>Rev 覆盖度</td><td><span class="{{ 'text-success' if (v.rev_coverage_pct or 0) >= 90 else 'text-warning' if (v.rev_coverage_pct or 0) >= 70 else 'text-danger' }}">{{ "%.1f"|format(v.rev_coverage_pct or 0) }}%</span></td></tr>
                    <tr><td>平均覆盖度</td><td><strong>{{ "%.1f"|format(v.coverage_avg or 0) }}%</strong></td></tr>
                    <tr><td>Fwd 3'端惩罚</td><td>{{ "%.1f"|format(v.fwd_3prime_penalty or 0) }}</td></tr>
                    <tr><td>Rev 3'端惩罚</td><td>{{ "%.1f"|format(v.rev_3prime_penalty or 0) }}</td></tr>
                </table>
                {% endif %}
            </div>
        </div>
        {% endif %}
    </div>

    <div class="col-md-4">
        <div class="card mb-3">
            <div class="card-header fw-bold">下载</div>
            <div class="card-body">
                <a href="/api/primer/{{ p.primer_id }}?format=fasta" class="btn btn-success w-100 mb-2">下载 FASTA</a>
                <a href="/api/primer/{{ p.primer_id }}?format=json" class="btn btn-info w-100">下载 JSON</a>
            </div>
        </div>
        {% if v and ((v.blast_specificity_score or 0) > 0 or (v.blast_rev_target_hits or 0) > 0) %}
        <div class="card mb-3">
            <div class="card-header fw-bold">BLAST 特异性</div>
            <div class="card-body">
                <p>特异性评分: <strong>{{ '%.1f'|format(v.blast_specificity_score or 0) }}%</strong></p>
                <table class="table table-sm mb-2">
                    <tr><td></td><td><small>FWD</small></td><td><small>REV</small></td></tr>
                    <tr><td>靶标命中</td><td>{{ v.blast_fwd_target_hits|default(0) }}</td><td>{{ v.blast_rev_target_hits|default(0) }}</td></tr>
                    <tr><td>植物命中</td><td>{{ v.blast_fwd_plant_hits|default(0) }}</td><td>{{ v.blast_rev_plant_hits|default(0) }}</td></tr>
                    <tr><td>其他命中</td><td>{{ v.blast_fwd_other_hits|default(0) }}</td><td>{{ v.blast_rev_other_hits|default(0) }}</td></tr>
                </table>
                {% if v.blast_offtarget_top %}<p class="text-warning small">脱靶物种: {{ v.blast_offtarget_top[:120] }}</p>{% endif %}
            </div>
        </div>
        {% endif %}

        {% if epcr %}
        <div class="card mb-3">
            <div class="card-header fw-bold"><i class="bi-diagram-3"></i> 电子PCR扩增子</div>
            <div class="card-body" style="max-height:400px;overflow-y:auto">
                <p class="small text-muted">方向相向 + 距离 ≤ {{ 5000 }}bp 的配对命中</p>
                {% for a in epcr %}
                <div style="border-left:3px solid {{ '#198754' if a.is_target else '#dc3545' if a.is_plant else '#6c757d' }};padding:4px 8px;margin:4px 0;font-size:12px">
                    <div style="display:flex;justify-content:space-between">
                        <span style="font-weight:600;max-width:180px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="{{ a.seq_id }}">{{ a.seq_id }}</span>
                        <span style="font-weight:700;min-width:50px;text-align:right">{{ a.amp_len }}bp</span>
                    </div>
                    <div class="text-muted" style="font-size:10px;max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ a.desc }}</div>
                    <span class="badge bg-{{ 'success' if a.is_target else 'danger' if a.is_plant else 'secondary' }}" style="font-size:9px">{{ '靶标' if a.is_target else '植物' if a.is_plant else '其他' }}</span>
                </div>
                {% endfor %}
                {% if epcr|length >= 50 %}<p class="small text-muted mt-1">仅显示前50条</p>{% endif %}
            </div>
        </div>
        {% endif %}
        <div class="card">
            <div class="card-header fw-bold">相关引物</div>
            <div class="card-body">
                <p class="text-muted">同一物种的其他引物对</p>
                <a href="/species/{{ p.species_name | urlencode }}" class="btn btn-outline-primary btn-sm">查看全部 →</a>
            </div>
        </div>
    </div>
</div>
{% endblock %}''')


BROWSE_TEMPLATE = BASE_TEMPLATE.replace('{% block content %}{% endblock %}', '''{% block content %}
<h2 class="mt-4"><i class="bi-list"></i> 浏览物种</h2>

<div class="row mb-3">
    <div class="col-md-4">
        <input type="text" class="form-control" id="filterInput" placeholder="过滤物种名...">
    </div>
</div>

<div class="table-responsive">
<table class="table table-hover" id="speciesTable">
    <thead class="table-dark">
        <tr>
            <th>物种</th><th>属</th><th>科</th><th>优先级</th><th>引物数</th><th>平均分</th>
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

DESIGN_TEMPLATE = BASE_TEMPLATE.replace('{% block content %}{% endblock %}', r'''{% block content %}
<h2 class="mt-4"><i class="bi-pencil-square"></i> 引物设计</h2>
<p class="text-muted">上传FASTA序列或选择已知病毒物种，在线设计PCR/qPCR/简并/平铺引物。</p>

<ul class="nav nav-tabs mb-3" id="designTabs">
    <li class="nav-item"><button class="nav-link active" data-bs-toggle="tab" data-bs-target="#tab-upload">上传FASTA</button></li>
    <li class="nav-item"><button class="nav-link" data-bs-toggle="tab" data-bs-target="#tab-species">已知病毒物种</button></li>
    <li class="nav-item"><button class="nav-link" data-bs-toggle="tab" data-bs-target="#tab-jobs">设计任务 ({{ jobs|length }})</button></li>
</ul>

<div class="tab-content">
    <!-- Tab 1: Upload FASTA -->
        <!-- Tab 1: Upload FASTA -->
    <div class="tab-pane fade show active" id="tab-upload">
        <div class="card"><div class="card-body">
            <h5><i class="bi-cloud-upload"></i> 上传/粘贴序列</h5>
            <!-- Input mode switch -->
            <div class="btn-group btn-group-sm mb-3" role="group">
                <input type="radio" class="btn-check" name="inputMode" id="mode-file" value="file" checked>
                <label class="btn btn-outline-secondary" for="mode-file"><i class="bi-file-earmark"></i> 上传文件</label>
                <input type="radio" class="btn-check" name="inputMode" id="mode-paste" value="paste">
                <label class="btn btn-outline-secondary" for="mode-paste"><i class="bi-clipboard"></i> 粘贴序列</label>
            </div>

            <!-- File upload area -->
            <div id="fileUploadArea">
                <div class="row g-3">
                    <div class="col-md-8">
                        <label class="form-label">FASTA文件 (.fa/.fasta/.fna)</label>
                        <input type="file" name="fasta" id="fastaFile" class="form-control" accept=".fa,.fasta,.fna">
                    </div>
                    <div class="col-md-4 d-flex align-items-end">
                        <button type="button" class="btn btn-outline-info btn-sm" onclick="loadExample()" title="加载示例FASTA序列">
                            <i class="bi-lightbulb"></i> 加载示例
                        </button>
                    </div>
                </div>
            </div>

            <!-- Paste area -->
            <div id="pasteArea" style="display:none">
                <label class="form-label">粘贴FASTA序列 <small class="text-muted">(或纯序列，自动包装为FASTA)</small></label>
                <textarea id="pasteSeq" class="form-control font-monospace" rows="8"
                    style="font-size:13px; resize:vertical"
                    placeholder=">seq1&#10;ATGCGTACGTAGCTAGCTAGCATCGATCGTAGCTAGCTAGCTAGCTAGC&#10;>seq2&#10;ATGCGTACGTAGCTAGCATCGATCGTAGCTAGCTAGCTAGCTAGCTGA&#10;&#10;支持FASTA格式，也支持直接粘贴纯序列（会自动包装）"></textarea>
                <div class="mt-2">
                    <small id="pasteCharCount" class="text-muted">0 碱基</small>
                    <button type="button" class="btn btn-outline-info btn-sm float-end" onclick="loadExample()">
                        <i class="bi-lightbulb"></i> 加载示例
                    </button>
                </div>
            </div>

            <form id="uploadForm" enctype="multipart/form-data">
                <div class="row g-3 mt-2">
                    <div class="col-md-6">
                        <label class="form-label">物种名称 (可选)</label>
                        <input type="text" name="species_name" id="speciesName" class="form-control" placeholder="如 Tobacco mosaic virus">
                    </div>
                    <div class="col-md-3">
                        <label class="form-label">设计模式</label>
                        <select name="mode" class="form-select">
                            <option value="PCR">PCR 常规检测</option>
                            <option value="qPCR">qPCR 荧光定量 (+探针)</option>
                            <option value="DEGENERATE">简并引物 (varVAMP)</option>
                            <option value="TILED">全基因组平铺 (Olivar)</option>
                        </select>
                    </div>
                    <div class="col-md-1">
                        <label class="form-label">对数</label>
                        <input type="number" name="num_pairs" class="form-control" value="5" min="1" max="20">
                    </div>
                    <div class="col-md-1">
                        <label class="form-label">最小bp</label>
                        <input type="number" name="prod_min" class="form-control" value="250" min="60" max="2000">
                    </div>
                    <div class="col-md-1">
                        <label class="form-label">最大bp</label>
                        <input type="number" name="prod_max" class="form-control" value="1000" min="80" max="5000">
                    </div>
                    <div class="col-md-3 d-flex align-items-end">
                        <button type="submit" class="btn btn-primary w-100" id="uploadBtn">
                            <i class="bi-rocket-takeoff"></i> 开始设计
                        </button>
                    </div>
                </div>
                <!-- Hidden fields for paste mode -->
                <input type="hidden" name="paste_seq" id="hiddenPasteSeq" value="">
            </form>
            <div id="uploadStatus" class="mt-3" style="display:none"></div>
        </div></div>
    </div>

<!-- Tab 2: Known Species -->
    <div class="tab-pane fade" id="tab-species">
        <div class="card"><div class="card-body">
            <h5><i class="bi-virus"></i> 选择已知病毒物种</h5>
            <div class="row g-3 mb-3">
                <div class="col-md-8">
                    <input type="text" id="speciesSearch" class="form-control" placeholder="输入病毒名称搜索...">
                </div>
                <div class="col-md-4">
                    <button class="btn btn-outline-primary w-100" onclick="searchSpecies()">
                        <i class="bi-search"></i> 搜索
                    </button>
                </div>
            </div>
            <div id="speciesList" class="list-group" style="max-height: 400px; overflow-y: auto">
                <div class="text-muted p-3">输入关键词搜索可用物种...</div>
            </div>
            <div id="speciesDesignForm" class="mt-3" style="display:none">
                <hr>
                <h6 id="selectedSpeciesName"></h6>
                <div class="row g-3">
                    <div class="col-md-3">
                        <label class="form-label">设计模式</label>
                        <select id="spMode" class="form-select">
                            <option value="PCR">PCR</option>
                            <option value="qPCR">qPCR</option>
                            <option value="DEGENERATE">Degenerate</option>
                            <option value="TILED">Tiled</option>
                        </select>
                    </div>
                    <div class="col-md-2">
                        <label class="form-label">引物对数</label>
                        <input type="number" id="spNum" class="form-control" value="5" min="1" max="20">
                    </div>
                    <div class="col-md-3 d-flex align-items-end">
                        <button class="btn btn-success w-100" onclick="designForSpecies()">
                            <i class="bi-rocket-takeoff"></i> 设计引物
                        </button>
                    </div>
                </div>
                <div id="speciesStatus" class="mt-2"></div>
            </div>
        </div></div>
    </div>

    <!-- Tab 3: Job History -->
    <div class="tab-pane fade" id="tab-jobs">
        <div class="card"><div class="card-body">
            <h5><i class="bi-list-check"></i> 设计任务列表</h5>
            <div id="jobsList">
                {% if jobs %}
                <table class="table table-sm">
                    <thead><tr><th>任务ID</th><th>物种</th><th>模式</th><th>状态</th><th>引物数</th><th>时间</th><th>操作</th></tr></thead>
                    <tbody>
                    {% for j in jobs %}
                    <tr>
                        <td><code>{{ j.job_id[:8] }}</code></td>
                        <td>{{ j.species_name[:30] }}</td>
                        <td><span class="badge bg-secondary">{{ j.design_mode }}</span></td>
                        <td><span class="badge bg-{{ 'success' if j.status=='completed' else 'warning' if j.status=='running' else 'danger' if j.status=='failed' else 'info' }}">{{ j.status }}</span></td>
                        <td>{{ j.primer_count }}</td>
                        <td><small>{{ j.created_at[:16] }}</small></td>
                        <td>
                            {% if j.status == 'completed' %}
                            <button class="btn btn-sm btn-outline-primary" onclick="pollJob('{{ j.job_id }}')">查看结果</button>
                            {% elif j.status == 'running' %}
                            <button class="btn btn-sm btn-outline-warning" onclick="pollJob('{{ j.job_id }}')">刷新</button>
                            {% endif %}
                        </td>
                    </tr>
                    {% endfor %}
                    </tbody>
                </table>
                {% else %}
                <p class="text-muted">暂无设计任务。上传FASTA或选择物种开始设计。</p>
                {% endif %}
            </div>
        </div></div>
    </div>
</div>

<script>
// ── Inline results table builder ──
var _lastJobId = null;
function buildResultsTable(results, speciesName, designMode) {
    if (!results || results.length === 0) {
        return '<div class="alert alert-warning">未设计出引物，请尝试调整参数或使用其他序列。</div>';
    }

    // ── 构建基因组结合位置可视化 SVG ──
    var genomeViz = '';
    var hasPositions = false;
    for (var i = 0; i < results.length; i++) {
        var fs = parseInt(results[i].Fwd_Start) || 0;
        var rs = parseInt(results[i].Rev_Start) || 0;
        if (fs > 0 && rs > 0) { hasPositions = true; break; }
    }
    if (hasPositions) {
        // 估算基因组长度
        var maxPos = 0;
        for (var i = 0; i < results.length; i++) {
            var rs2 = parseInt(results[i].Rev_Start) || 0;
            if (rs2 > maxPos) maxPos = rs2;
        }
        var genomeLen = Math.max(maxPos + 200, 500);
        // 颜色方案
        var colors = ['#e03131','#1971c2','#2b8a3e','#e8590c','#862e9c',
                      '#c92a2a','#1864ab','#2f9e44','#d9480f','#9c36b5'];
        var svgW = 780, svgH = 22 * results.length + 40, padL = 55, padR = 60, barW = svgW - padL - padR;
        genomeViz = '<div class="mt-2 mb-3 p-2 bg-light rounded"><strong><i class="bi-diagram-3"></i> 引物结合位置 (基因组 ~' + genomeLen.toLocaleString() + ' bp)</strong>';
        genomeViz += '<svg width="100%" viewBox="0 0 ' + svgW + ' ' + svgH + '" style="max-width:820px; font-family:Consolas,monospace; font-size:11px;">';
        // 基因组主干
        genomeViz += '<rect x="' + padL + '" y="' + (svgH - 16) + '" width="' + barW + '" height="6" rx="3" fill="#dee2e6" stroke="#adb5bd" stroke-width="1"/>';
        // 刻度标记
        for (var t = 0; t <= 1; t += 0.25) {
            var tx = padL + t * barW;
            genomeViz += '<line x1="' + tx + '" y1="' + (svgH - 20) + '" x2="' + tx + '" y2="' + (svgH - 10) + '" stroke="#868e96" stroke-width="1"/>';
            genomeViz += '<text x="' + tx + '" y="' + (svgH - 2) + '" text-anchor="middle" fill="#495057">' + Math.round(t * genomeLen) + '</text>';
        }
        // 每对引物
        for (var i = 0; i < results.length; i++) {
            var r = results[i];
            var fs2 = parseInt(r.Fwd_Start) || 0;
            var rs2 = parseInt(r.Rev_Start) || 0;
            var fLen = (r.Fwd_Seq || '').length || 20;
            var rLen = (r.Rev_Seq || '').length || 20;
            if (fs2 <= 0 || rs2 <= 0) continue;
            var col = colors[i % colors.length];
            var y = 4 + i * 22;
            var fLeft = padL + (fs2 / genomeLen) * barW;
            var fW = Math.max((fLen / genomeLen) * barW, 3);
            var rLeft = padL + (rs2 / genomeLen) * barW;
            var rW = Math.max((rLen / genomeLen) * barW, 3);
            // 产物连接线
            var ampLeft = fLeft + fW;
            var ampW = rLeft - (fLeft + fW);
            if (ampW > 0) {
                genomeViz += '<rect x="' + ampLeft + '" y="' + (y + 5) + '" width="' + ampW + '" height="3" fill="' + col + '" opacity="0.3" rx="1"/>';
            }
            // Fwd 块
            genomeViz += '<rect x="' + fLeft + '" y="' + y + '" width="' + fW + '" height="8" fill="' + col + '" opacity="0.85" rx="2"/>';
            genomeViz += '<text x="' + Math.max(fLeft - 2, padL - 50) + '" y="' + (y + 7) + '" text-anchor="end" fill="' + col + '" font-weight="bold">F' + (i+1) + '</text>';
            // Rev 块  
            genomeViz += '<rect x="' + rLeft + '" y="' + y + '" width="' + rW + '" height="8" fill="' + col + '" opacity="0.55" rx="2"/>';
            // 坐标标注
            genomeViz += '<text x="' + (rLeft + rW + 3) + '" y="' + (y + 7) + '" fill="' + col + '" font-size="9">' + fs2 + '..' + (rs2 + rLen) + '</text>';
        }
        genomeViz += '</svg></div>';
    }

    // ── 模拟凝胶电泳 SVG ──
    var gelViz = '';
    var products = [];
    for (var i = 0; i < results.length; i++) {
        var pv = parseInt(results[i].Product) || 0;
        if (pv > 0) products.push({idx: i, size: pv});
    }
    if (products.length > 0) {
        // Sort by product size ascending (smaller = runs further = higher band)
        products.sort(function(a, b) { return a.size - b.size; });
        var gelW = 440, gelH = 22 * products.length + 80, laneX = 180, laneW = 200, padT = 35, padB = 25;
        // DNA ladder reference sizes
        var ladder = [100, 200, 300, 400, 500, 700, 1000, 1500];
        var maxSize = Math.max.apply(null, ladder.concat(products.map(function(p) { return p.size; })));
        var scale = function(sz) { return padT + (1 - Math.log(sz) / Math.log(maxSize + 1)) * (gelH - padT - padB); };

        var gelColors = ['#e03131','#1971c2','#2b8a3e','#e8590c','#862e9c',
                         '#c92a2a','#1864ab','#2f9e44','#d9480f','#9c36b5'];
        gelViz = '<div class="mt-3 mb-3 p-2 bg-dark rounded text-white"><strong><i class="bi-droplet"></i> \u6a21\u62df\u51dd\u80f6\u7535\u6cf3</strong>';
        gelViz += ' <small class="text-white-50">(\u4ea7\u7269\u6761\u5e26)</small>';
        gelViz += '<svg width="100%" viewBox="0 0 ' + gelW + ' ' + gelH + '" style="max-width:480px; font-family:Consolas,monospace; font-size:10px;">';

        // Gel background
        gelViz += '<rect x="' + laneX + '" y="' + padT + '" width="' + laneW + '" height="' + (gelH - padT - padB) + '" fill="#1a1a2e" rx="4"/>';
        gelViz += '<rect x="' + laneX + '" y="' + padT + '" width="' + laneW + '" height="' + (gelH - padT - padB) + '" fill="url(#gelGrad)" rx="4" opacity="0.6"/>';

        // Gradient definition
        gelViz += '<defs><linearGradient id="gelGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#667eea" stop-opacity="0.15"/><stop offset="100%" stop-color="#764ba2" stop-opacity="0.05"/></linearGradient></defs>';

        // Well marks at top
        gelViz += '<rect x="' + (laneX + laneW/2 - 20) + '" y="' + (padT - 10) + '" width="40" height="10" fill="#333" rx="2" stroke="#555" stroke-width="1"/>';
        gelViz += '<text x="' + (laneX + laneW/2) + '" y="' + (padT - 14) + '" text-anchor="middle" fill="#aaa" font-size="9">\u70b9\u6837\u5b54</text>';

        // Ladder bands (lighter)
        for (var li = 0; li < ladder.length; li++) {
            var ly = scale(ladder[li]);
            gelViz += '<line x1="' + (laneX - 30) + '" y1="' + ly + '" x2="' + (laneX + laneW + 30) + '" y2="' + ly + '" stroke="#555" stroke-width="0.5" stroke-dasharray="3,3"/>';
            gelViz += '<text x="' + (laneX - 34) + '" y="' + (ly + 3) + '" text-anchor="end" fill="#888" font-size="9">' + ladder[li] + 'bp</text>';
        }

        // Sample bands
        for (var pi = 0; pi < products.length; pi++) {
            var p = products[pi];
            var by = scale(p.size);
            var col = gelColors[p.idx % gelColors.length];
            // Glow
            gelViz += '<rect x="' + (laneX + 30) + '" y="' + (by - 3) + '" width="' + (laneW - 60) + '" height="6" fill="' + col + '" opacity="0.3" rx="3"/>';
            // Band
            gelViz += '<rect x="' + (laneX + 30) + '" y="' + (by - 2) + '" width="' + (laneW - 60) + '" height="4" fill="' + col + '" opacity="0.9" rx="2"/>';
            // Label
            gelViz += '<text x="' + (laneX + laneW + 6) + '" y="' + (by + 3) + '" fill="' + col + '" font-size="10" font-weight="bold">P' + (p.idx + 1) + ' ' + p.size + 'bp</text>';
        }

        gelViz += '</svg></div>';
    }

    var h = '<div class="card mt-3"><div class="card-header"><strong><i class="bi-clipboard-check"></i> 设计结果</strong>';
    h += ' <span class="badge bg-primary">' + (designMode || '') + '</span>';
    h += ' <small class="text-muted ms-2">' + (speciesName || '') + '</small>';
    h += ' <span class="float-end">';
    h += '<button class="btn btn-sm btn-outline-info me-1" onclick="downloadResults(\'json\')">JSON</button>';
    h += '<button class="btn btn-sm btn-outline-success me-1" onclick="downloadResults(\'tsv\')">TSV</button>';
    h += '<button class="btn btn-sm btn-outline-primary" onclick="downloadResults(\'fasta\')">FASTA</button>';
    h += '</span></div><div class="card-body">';
    h += genomeViz;
    h += '<div class="table-responsive"><table class="table table-hover table-sm">';
    h += '<thead class="table-dark"><tr><th>#</th><th>正向引物 (5\'→3\')</th><th>Tm</th><th>GC%</th><th>反向引物 (5\'→3\')</th><th>Tm</th><th>GC%</th><th>产物</th><th>方法</th><th>评分</th></tr></thead><tbody>';
    for (var i = 0; i < results.length; i++) {
        var r = results[i];
        var fwd = r.Fwd_Seq || '';
        var rev = r.Rev_Seq || '';
        // Robust number formatting
        var prodVal = parseInt(r.Product) || 0;
        var prod = prodVal > 0 ? (prodVal + ' bp') : '—';
        var tmF = isFinite(parseFloat(r.Fwd_Tm)) ? parseFloat(r.Fwd_Tm).toFixed(1) : '—';
        var tmR = isFinite(parseFloat(r.Rev_Tm)) ? parseFloat(r.Rev_Tm).toFixed(1) : '—';
        var gcF = isFinite(parseFloat(r.GC_Fwd)) ? parseFloat(r.GC_Fwd).toFixed(1) + '%' : '—';
        var gcR = isFinite(parseFloat(r.GC_Rev)) ? parseFloat(r.GC_Rev).toFixed(1) + '%' : '—';
        var method = r.Method || '—';
        var penalty = r.Penalty != null ? r.Penalty : '—';
        var probe = r.Probe_Seq || '';
        h += '<tr><td>' + (i + 1) + '</td>';
        h += '<td><span class="primer-seq">' + fwd + '</span></td>';
        h += '<td>' + tmF + '</td><td>' + gcF + '</td>';
        h += '<td><span class="primer-seq">' + rev + '</span></td>';
        h += '<td>' + tmR + '</td><td>' + gcR + '</td>';
        h += '<td>' + prod + '</td><td>' + method + '</td>';
        h += '<td>' + penalty + '</td></tr>';
        if (probe) {
            h += '<tr><td></td><td colspan="9"><span class="probe-seq">探针: ' + probe + '</span></td></tr>';
        }
    }
    h += '</tbody></table></div></div></div>';
    return h;
}
function downloadResults(fmt) {
    if (_lastJobId) window.open('/api/design/results/' + _lastJobId + '?format=' + fmt, '_blank');
}

// ── Paste mode & example ──
var SAMPLE_FASTA = ">TMV_example|Tobacco_mosaic_virus_complete_genome\nGTATTTTTACAACAATTACCAACAACAACAAACAACAAACAACATTACAATTACTA\nTTTACAATTACAATGGCTTACACTAGATCAGCAATCGAGTTTCAAAATCAACAAGAA\nTCGACTACCTCTGCATCCGCCGGTTACGTGTCCAACGTTAGACAAGCCAACACGGCT\nATCCAGCAGACTATAGCTAATCTACTCAACACTATCCGTGCTAACAACGCTAGCCAG\nTCAGAGTCAGCCTCTTTGTCAAGCGCTGACTACGAGACACTTCCTAACCCAAACCCA\nAAGCCCCCAACAATGAAGAGGCTCCTAACACTATCCTTTGAATCTGTACGCTCATGG\nTATGATGTAGATAATCCTACTAATCCTTTGTCAACTGACGATCCCGAGTTACTGTCT\nAAGGCGGTTGCTGATATGTGTGCTTCTGGTGACGCAATATCTGAATCAGATGAGTTC\nATAGATGCAGTTCTCATTGCTGCGGCATTCCCTTCGTACTTCGTAAAATTCTCACTT\nCGTTTTAGAAGTCTCATATCTAAATTGATATCTCCTGCGAGGTTTGGACCTAAGGTT\nATTAGAGAGTTTGAGAATTCAGTCGTTT\n>TMV_CP|capsid_protein_gene\nATGTCTTACAGTATCACTACTCCATCTCAGTTCGTGTTCTTGTCATCAGCGTGGGCC\nGACCCAATAGAGTTAATTAATTTATGTACTAATGCCTTAGGAAATCAGTTTCAAACA\nCAACAAGCTCGAACTGTCGTTCAAAGACAATTCAGTGAGTGGAAACCTTCACCAGGT\nTCGACGGTGCGTTTTCCTGACAGTGACTTCAAGGTCTTATCTGATTCGACCGCCGCT\nTCGTATATACACACCAATACCATAGTCGAGATACAGTCCGCATCAGGAATCTACAAC\nCAGAATGCTATTTTGGACGTGTTCAATACTGGAAGTCA";

function loadExample() {{
    if (document.getElementById('mode-paste').checked) {{
        document.getElementById('pasteSeq').value = SAMPLE_FASTA;
        var cnt = SAMPLE_FASTA.replace(/[^ATGCatgc]/g, '').length;
        document.getElementById('pasteCharCount').textContent = cnt + ' \u78b1\u57fa, ' + (SAMPLE_FASTA.split('\n').filter(function(l){{return l.startsWith('>');}}).length) + ' \u6761\u5e8f\u5217';
    }} else {{
        document.getElementById('speciesName').value = 'Tobacco mosaic virus (TMV example)';
        document.getElementById('hiddenPasteSeq').value = SAMPLE_FASTA;
    }}
}}

// Mode switch
document.getElementById('mode-file').addEventListener('change', function() {{
    document.getElementById('fileUploadArea').style.display = 'block';
    document.getElementById('pasteArea').style.display = 'none';
    document.getElementById('fastaFile').required = true;
    document.getElementById('hiddenPasteSeq').value = '';
}});
document.getElementById('mode-paste').addEventListener('change', function() {{
    document.getElementById('fileUploadArea').style.display = 'none';
    document.getElementById('pasteArea').style.display = 'block';
    document.getElementById('fastaFile').required = false;
}});

// Paste char counter
document.getElementById('pasteSeq').addEventListener('input', function() {{
    var raw = this.value;
    var cnt = raw.replace(/[^ATGCatgc]/g, '').length;
    var seqs = raw.split('\n').filter(function(l){{return l.startsWith('>');}}).length || (raw.trim() ? 1 : 0);
    document.getElementById('pasteCharCount').textContent = cnt + ' \u78b1\u57fa, ' + seqs + ' \u6761\u5e8f\u5217';
}});

// ── Upload handler ──
document.getElementById("uploadForm").addEventListener("submit", async function(e) {{
    e.preventDefault();
    var btn = document.getElementById("uploadBtn");
    var status = document.getElementById("uploadStatus");
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner-border spinner-border-sm"></span> \u63d0\u4ea4\u4e2d...';
    status.style.display = "block";

    // Check if paste mode
    var pasteSeq = document.getElementById('pasteSeq').value.trim();
    if (pasteSeq && document.getElementById('mode-paste').checked) {{
        if (!pasteSeq.startsWith('>')) {{
            pasteSeq = '>seq1\n' + pasteSeq.replace(/\s+/g, '\n').replace(/(.{{60}})/g, '$1\n');
        }}
        var blob = new Blob([pasteSeq], {{type: 'text/plain'}});
        var form = new FormData();
        form.append('fasta', blob, 'pasted.fasta');
        form.append('species_name', document.getElementById('speciesName').value);
        form.append('mode', document.querySelector('[name="mode"]').value);
        form.append('num_pairs', document.querySelector('[name="num_pairs"]').value);
        form.append('prod_min', document.querySelector('[name="prod_min"]').value);
        form.append('prod_max', document.querySelector('[name="prod_max"]').value);
        submitDesign(form, btn, status);
        return;
    }}

    var form = new FormData(this);
    submitDesign(form, btn, status);
}});
async function submitDesign(form, btn, status) {{
    status.innerHTML = '<div class="alert alert-info">\u6b63\u5728\u63d0\u4ea4\u8bbe\u8ba1\u4efb\u52a1...</div>';
    try {{
        var resp = await fetch("/api/design/upload", {{method: "POST", body: form}});
        var data = await resp.json();
        if (data.error) {{
            status.innerHTML = '<div class="alert alert-danger">' + data.error + '</div>';
        }} else {{
            status.innerHTML = '<div class="alert alert-info"><div class="spinner-border spinner-border-sm"></div> \u4efb\u52a1 <code>' + data.job_id + '</code> \u5df2\u63d0\u4ea4\uff0c\u6b63\u5728\u8bbe\u8ba1\u4e2d...</div>';
            startPolling(data.job_id, status, form.get('species_name') || 'custom_input', form.get('mode') || 'PCR');
        }}
    }} catch(err) {{
        status.innerHTML = '<div class="alert alert-danger">\u7f51\u7edc\u9519\u8bef: ' + err.message + '</div>';
    }}
    btn.disabled = false;
    btn.innerHTML = '<i class="bi-rocket-takeoff"></i> \u5f00\u59cb\u8bbe\u8ba1';
}}
function startPolling(jobId, el, speciesName, designMode) {
    var iv = setInterval(async function() {
        try {
            var r = await fetch("/api/design/status/" + jobId);
            var d = await r.json();
            if (d.status === "completed") {
                clearInterval(iv);
                _lastJobId = jobId;
                try {
                    var rr = await fetch("/api/design/results/" + jobId + "?format=json");
                    var results = await rr.json();
                    if (results.error) {
                        el.innerHTML = '<div class="alert alert-danger">' + results.error + '</div>';
                    } else {
                        el.innerHTML = '<div class="alert alert-success"><i class="bi-check-circle"></i> 设计完成! <strong>' + (results.length || 0) + '</strong> 对引物</div>'
                            + buildResultsTable(results, speciesName || d.species_name, designMode || d.design_mode);
                    }
                } catch(e2) {
                    el.innerHTML = '<div class="alert alert-warning">设计完成但获取结果失败: ' + e2.message + '</div>';
                }
            } else if (d.status === "failed") {
                clearInterval(iv);
                el.innerHTML = '<div class="alert alert-danger"><i class="bi-exclamation-triangle"></i> 设计失败: ' + (d.error || "未知错误") + '</div>';
            } else {
                el.innerHTML = '<div class="alert alert-info"><div class="spinner-border spinner-border-sm"></div> ' + (d.progress_msg || "设计中...") + ' (' + (d.progress_pct || 0) + '%)</div>';
            }
        } catch(e) { clearInterval(iv); }
    }, 3000);
}

// Species search
async function searchSpecies() {
    var q = document.getElementById("speciesSearch").value;
    var list = document.getElementById("speciesList");
    list.innerHTML = '<div class="text-muted p-3">搜索中...</div>';
    try {
        var r = await fetch("/api/design/species-list?q=" + encodeURIComponent(q));
        var data = await r.json();
        if (data.species.length === 0) {
            list.innerHTML = '<div class="text-muted p-3">未找到匹配物种。请尝试其他关键词。</div>';
        } else {
            list.innerHTML = data.species.map(function(s) {
                return '<a href="#" class="list-group-item list-group-item-action" onclick="selectSpecies(\'' + s.species_name + '\', ' + s.n_sequences + '); return false">' +
                    '<strong>' + s.species_name + '</strong> <span class="badge bg-info float-end">' + s.n_sequences + ' 条序列</span>' +
                    '<br><small class="text-muted">' + s.file_size_kb + ' KB</small></a>';
            }).join("");
        }
    } catch(e) {
        list.innerHTML = '<div class="text-danger p-3">搜索失败: ' + e.message + '</div>';
    }
}

var selectedSpecies = "";
function selectSpecies(name, nseq) {
    selectedSpecies = name;
    document.getElementById("selectedSpeciesName").innerHTML = '<i class="bi-virus"></i> ' + name + ' <span class="badge bg-info">' + nseq + ' 条序列</span>';
    document.getElementById("speciesDesignForm").style.display = "block";
    // Highlight
    document.querySelectorAll("#speciesList .list-group-item").forEach(function(el) {
        el.classList.remove("active");
        if (el.textContent.includes(name)) el.classList.add("active");
    });
}

async function designForSpecies() {
    var status = document.getElementById("speciesStatus");
    status.innerHTML = '<div class="alert alert-info">提交任务...</div>';
    try {
        var r = await fetch("/api/design/species/" + encodeURIComponent(selectedSpecies), {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({
                mode: document.getElementById("spMode").value,
                num_pairs: parseInt(document.getElementById("spNum").value)
            })
        });
        var data = await r.json();
        if (data.error) {
            status.innerHTML = '<div class="alert alert-danger">' + data.error + '</div>';
        } else {
            status.innerHTML = '<div class="alert alert-info"><div class="spinner-border spinner-border-sm"></div> 任务 <code>' + data.job_id + '</code> 已提交，正在设计中...</div>';
            startPolling(data.job_id, status, selectedSpecies, document.getElementById("spMode").value);
        }
    } catch(e) {
        status.innerHTML = '<div class="alert alert-danger">错误: ' + e.message + '</div>';
    }
}

function pollJob(jobId) {
    // Jump to upload tab and show inline results for this job
    var tab = document.querySelector('[data-bs-target="#tab-upload"]');
    if (tab) { var bt = new bootstrap.Tab(tab); bt.show(); }
    var status = document.getElementById("uploadStatus");
    status.style.display = "block";
    status.innerHTML = '<div class="alert alert-info"><div class="spinner-border spinner-border-sm"></div> 加载任务 <code>' + jobId + '</code>...</div>';
    startPolling(jobId, status, '', '');
}

// Enter key search
document.getElementById("speciesSearch").addEventListener("keydown", function(e) {
    if (e.key === "Enter") { e.preventDefault(); searchSpecies(); }
});

// Auto-fill species from species detail page
(function() {
    var sp = sessionStorage.getItem('designSpecies');
    if (sp) {
        var el = document.getElementById('speciesSearch');
        if (el) { el.value = sp; }
        // Switch to species tab
        setTimeout(function() {
            var tab = document.querySelector('[data-bs-target="#tab-species"]');
            if (tab) { var bt = new bootstrap.Tab(tab); bt.show(); }
            searchSpecies();
        }, 300);
        sessionStorage.removeItem('designSpecies');
    }
})();
// Auto-load job from URL param (redirected from results page)
(function() {
    var params = new URLSearchParams(window.location.search);
    var jid = params.get('job_id');
    if (jid) {
        var tab = document.querySelector('[data-bs-target="#tab-upload"]');
        if (tab) { var bt = new bootstrap.Tab(tab); bt.show(); }
        var status = document.getElementById("uploadStatus");
        status.style.display = "block";
        status.innerHTML = '<div class="alert alert-info"><div class="spinner-border spinner-border-sm"></div> 加载任务 <code>' + jid + '</code>...</div>';
        startPolling(jid, status, '', '');
    }
})();
</script>
{% endblock %}''')



# ======================================================================
# Flask 应用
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
            'SELECT COUNT(DISTINCT family) FROM taxonomy WHERE family != ""'
        ).fetchone()[0]

        # 类型分布: SQL 聚合 (原来是取回 8 万行后在 Jinja 里逐行计时)
        type_counts = {t: 0 for t in ('PCR', 'qPCR', 'DEGENERATE', 'TILED')}
        for row in c.execute(
            'SELECT primer_type, COUNT(*) AS n FROM primers GROUP BY primer_type'
        ):
            type_counts[row['primer_type']] = row['n']

        # TILED 口径：组合数 / 不同寡核苷酸 / 有配对的窗口数
        tiled_pairs = c.execute(
            "SELECT COUNT(*) FROM primers WHERE primer_type='TILED'").fetchone()[0]
        tiled_oligos = c.execute(
            "SELECT COUNT(*) FROM (SELECT fwd_sequence FROM primers WHERE primer_type='TILED' "
            "UNION SELECT rev_sequence FROM primers WHERE primer_type='TILED')").fetchone()[0]
        tiled_tiles = c.execute(
            "SELECT COUNT(DISTINCT species_name || '|' || tile_id) FROM primers "
            "WHERE primer_type='TILED' AND tile_id IS NOT NULL AND tile_id != ''").fetchone()[0]

        # LAMP（2026-11-24；表不存在时按 0 处理）
        lamp_count = lamp_species = 0
        try:
            row = c.execute('SELECT COUNT(*), COUNT(DISTINCT species_name) '
                            'FROM lamp_primers').fetchone()
            lamp_count, lamp_species = row[0], row[1]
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

        return {
            'species_count': species_count,
            'primer_count': primer_count,
            'recommended_count': recommended_count,
            'families_count': families_count,
            'type_counts': type_counts,
            'top_by_type': top_by_type,
            'lamp_count': lamp_count or 0,
            'lamp_species': lamp_species or 0,
            'tiled_pairs': tiled_pairs,
            'tiled_oligos': tiled_oligos,
            'tiled_tiles': tiled_tiles,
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
    pvdb_sso.install_identity(app)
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
        """计算交叉二聚体最长匹配bp数"""
        from Bio.Seq import Seq
        rc_rev = str(Seq(rev).reverse_complement())
        best = 0
        for i in range(len(fwd)):
            for j in range(i + 3, min(i + 13, len(fwd) + 1)):
                if fwd[i:j] in rc_rev: best = max(best, j - i)
        return best

    app.jinja_env.globals['_dimer_bp'] = _dimer_bp
    app.jinja_env.globals['_cross_dimer_bp'] = _cross_dimer_bp
    # ── Design service ──
    app.config['BASE_TEMPLATE'] = BASE_TEMPLATE
    app.config['DESIGN_TEMPLATE'] = DESIGN_TEMPLATE
    if DESIGN_SERVICE_AVAILABLE:
        from pathlib import Path as _Path
        mgr = DesignJobManager(
            jobs_dir=_Path("design_jobs"),
            species_fasta_dir=_Path("split_species/species")
        )
        app.config['design_mgr'] = mgr
        try:
            from design_web_routes import register_design_routes
            register_design_routes(app)
            print("Design routes registered")
        except ImportError as e:
            print(f"Warning: design_web_routes not available: {e}")
    else:
        print("Warning: DesignJobManager not available")


    # ========== 首页 ==========
    @app.route('/')
    def index():
        # 统计类查询全部走 300s TTL 缓存 (见 _get_home_stats), 避免每个请求重扫全表
        stats = _get_home_stats()

        meta_description = (
            f"植物病毒引物数据库：{stats['primer_count']:,} 对 PCR/qPCR/简并/平铺引物，"
            f"覆盖 {stats['species_count']:,} 种植物病毒，Primer3/varVAMP/Olivar 设计，提供 REST API。"
        )

        return render_template_string(INDEX_TEMPLATE,
            species_count=stats['species_count'],
            primer_count=stats['primer_count'],
            type_counts=stats['type_counts'],
            recommended_count=stats['recommended_count'],
            families_count=stats['families_count'],
            top_by_type=stats['top_by_type'],
            lamp_count=stats.get('lamp_count', 0),
            lamp_species=stats.get('lamp_species', 0),
            tiled_pairs=stats.get('tiled_pairs', 0),
            tiled_oligos=stats.get('tiled_oligos', 0),
            tiled_tiles=stats.get('tiled_tiles', 0),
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

        where = ['1=1']
        params = []

        if query:
            terms = _expand_search_terms(query)
            sp_clauses = ' OR '.join(['p.species_name LIKE ?'] * len(terms))
            where.append(f'''({sp_clauses} OR t.genus LIKE ?
                          OR t.family LIKE ? OR p.fwd_sequence LIKE ?
                          OR p.rev_sequence LIKE ?)''')
            like_q = f'%{query}%'
            params.extend([f'%{t}%' for t in terms])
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

    # ========== 物种详情 ==========
    @app.route('/species/<path:species>')
    def species_detail(species):
        from urllib.parse import unquote
        species = unquote(species)
        db = get_db()
        c = db.cursor()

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

        # 基因组长度估计
        est_genome_len = int(taxonomy.get('genome_length', 0) or 0)

        # LAMP 六引物组（2026-11-24；表不存在时为空）
        lamp_sets = []
        try:
            c.execute('SELECT * FROM lamp_primers WHERE species_name = ? '
                      'ORDER BY segment, rank', (species,))
            lamp_sets = [dict(r) for r in c.fetchall()]
        except sqlite3.OperationalError:
            pass

        return render_template_string(SPECIES_TEMPLATE,
            species=species, taxonomy=taxonomy,
            primers=primers, recommended_count=recommended_count,
            lamp_sets=lamp_sets,
            est_genome_len=est_genome_len,
            year=datetime.now().year
        )

    # ========== 电子PCR扩增子计算 ==========
    BLAST_DIR = Path("designed_primers/blast")
    MAX_EPCR_AMP_LEN = 5000

    def _compute_epcr_amplicons(species, ptype, pair_id):
        """从 BLAST CSV 中提取配对扩增子（方向相向 + 距离 ≤ 5000bp）"""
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
            # 读取所有匹配的CSV，找到属于此引物对的命中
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

            # 找配对扩增子
            for sid in set(fwd_by_seq.keys()) & set(rev_by_seq.keys()):
                if sid in {'nan', 'None', ''}: continue
                for _, fh in fwd_by_seq[sid].iterrows():
                    for _, rh in rev_by_seq[sid].iterrows():
                        f_plus = fh['Sstart'] < fh['Send']
                        r_plus = rh['Sstart'] < rh['Send']
                        if f_plus == r_plus:
                            continue  # 同向 → 无法扩增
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
            return "引物未找到", 404

        c.execute('SELECT * FROM validation WHERE primer_id = ?', (primer_id,))
        v_row = c.fetchone()

        p = dict(p_row)
        v = dict(v_row) if v_row else None

        # 基因组长度
        c.execute('SELECT genome_length FROM taxonomy WHERE species_name = ?',
                  (p.get('species_name', ''),))
        tax_row = c.fetchone()
        genome_len = tax_row['genome_length'] if tax_row else 0

        # 电子PCR扩增子
        epcr = _compute_epcr_amplicons(
            p.get('species_name', ''), p.get('primer_type', ''), p.get('pair_id', '')
        )

        return render_template_string(PRIMER_DETAIL_TEMPLATE,
            p=p, v=v, epcr=epcr, genome_len=genome_len, year=datetime.now().year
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
        n_sets = n_species = n_with_lf = 0
        try:
            where = ''
            params = []
            if q:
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
            c.execute('SELECT COUNT(*), COUNT(DISTINCT species_name), '
                      "SUM(CASE WHEN lf_seq != '' THEN 1 ELSE 0 END) "
                      'FROM lamp_primers')
            n_sets, n_species, n_with_lf = c.fetchone()
            n_with_lf = n_with_lf or 0
        except sqlite3.OperationalError:
            pass
        return render_template_string(
            LAMP_TEMPLATE, q=q, species_rows=species_rows,
            n_sets=n_sets or 0, n_species=n_species or 0,
            n_with_lf=n_with_lf, year=datetime.now().year)

    # ========== 下载 ==========
    @app.route('/download')
    def download():
        return render_template_string(BASE_TEMPLATE.replace(
            '{% block content %}{% endblock %}',
            '''{% block content %}
            <h2 class="mt-4"><i class="bi-download"></i> 数据下载</h2>
            <div class="row g-4 mt-2">
                <div class="col-md-4">
                    <div class="card"><div class="card-body text-center">
                        <i class="bi-filetype-fasta" style="font-size:3em;color:#198754"></i>
                        <h5 class="mt-2">全部引物 FASTA</h5>
                        <p class="text-muted">所有推荐引物的 FASTA 格式</p>
                        <a href="/api/all_primers?format=fasta" class="btn btn-success">下载</a>
                    </div></div>
                </div>
                <div class="col-md-4">
                    <div class="card"><div class="card-body text-center">
                        <i class="bi-filetype-csv" style="font-size:3em;color:#0d6efd"></i>
                        <h5 class="mt-2">引物列表 CSV</h5>
                        <p class="text-muted">完整引物信息表格</p>
                        <a href="/api/all_primers?format=csv" class="btn btn-primary">下载</a>
                    </div></div>
                </div>
                <div class="col-md-4">
                    <div class="card"><div class="card-body text-center">
                        <i class="bi-database" style="font-size:3em;color:#6f42c1"></i>
                        <h5 class="mt-2">SQLite 数据库</h5>
                        <p class="text-muted">完整数据库文件（含 LAMP 表）</p>
                        <a href="/api/database" class="btn btn-secondary">下载</a>
                    </div></div>
                </div>
                <div class="col-md-4">
                    <div class="card"><div class="card-body text-center">
                        <i class="bi-thermometer-half" style="font-size:3em;color:#2b8a3e"></i>
                        <h5 class="mt-2">LAMP 六引物组 FASTA</h5>
                        <p class="text-muted">F3/B3/FIP/BIP/LF/LB 可订购序列</p>
                        <a href="/api/all_primers?type=LAMP&format=fasta" class="btn btn-success">下载</a>
                    </div></div>
                </div>
                <div class="col-md-4">
                    <div class="card"><div class="card-body text-center">
                        <i class="bi-filetype-csv" style="font-size:3em;color:#e8590c"></i>
                        <h5 class="mt-2">LAMP 列表 CSV</h5>
                        <p class="text-muted">每套一行的六引物组表</p>
                        <a href="/api/all_primers?type=LAMP&format=csv" class="btn btn-warning">下载</a>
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
                "/api/species/<name>": "按物种获取引物 (支持 ?format=json|fasta|csv)",
                "/api/primer/<id>": "按 ID 获取引物详情 (支持 ?format=json|fasta)",
                "/api/search": "搜索引物 (?q=关键词&type=PCR&recommendation=RECOMMENDED)",
                "/api/lamp": "LAMP 六引物组 (?species=&q=&limit=)",
                "/api/lamp/<id>": "LAMP 六引物组详情",
                "/api/all_primers": "获取全部引物 (?format=csv|fasta&recommendation=RECOMMENDED&type=LAMP)",
                "/api/stats": "获取数据库统计信息",
                "/api/database": "下载 SQLite 数据库文件",
                "/api/taxonomy/<name>": "获取分类学信息"
            }
        })

    @app.route('/api/species/<path:species>')
    def api_species(species):
        from urllib.parse import unquote
        species = unquote(species)
        fmt = request.args.get('format', 'json')
        db = get_db()
        c = db.cursor()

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

        # LAMP 分表检索（type=LAMP）
        if ptype.upper() == 'LAMP':
            try:
                lw, lp = ['1=1'], []
                if query:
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
            where.append('(' + ' OR '.join(['p.species_name LIKE ?'] * len(terms)) + ')')
            params.extend([f'%{t}%' for t in terms])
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
        try:
            where, params = ['1=1'], []
            if species:
                where.append('species_name = ?')
                params.append(species)
            if q:
                where.append('(species_name LIKE ? OR set_id LIKE ?)')
                params.extend(['%' + q + '%', '%' + q + '%'])
            c.execute(
                'SELECT * FROM lamp_primers WHERE ' + ' AND '.join(where) +
                ' ORDER BY species_name, rank LIMIT ?', params + [limit])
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

        return jsonify(results[:500])  # JSON 限制 500 条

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

        # LAMP（2026-11-24）：单独计数，不改既有 by_type 口径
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

        return jsonify({
            "total_species": species_count,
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
            return jsonify({"reply": f"消息过长 (上限 {MAX_CHAT_MSG_BYTES // 1024} KB)。"}), 413
        srv_key = str(SERVER_AI_CONFIG.get('AI_API_KEY', '') or '').strip()
        if not api_key and srv_key:
            api_key = srv_key
        if not user_msg or not api_key:
            return jsonify({"reply": "服务器未配置 AI 服务，且未提供个人 API Key。可点击 ⚙ 填入你自己的 DeepSeek API Key（可选）。"}), 401

        context = data.get('context', 'primers')
        db = get_db()
        c = db.cursor()

        # 注入 AI 上下文的实时统计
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

        # 物种意图：用 NAME_MAP 别名词典直接扫描消息（拉丁名/通用名/缩写），
        # 命中后解析成 ICTV 规范名再查库。替换旧的触发词正则——旧正则在中英文
        # 绝大多数语序下都取不到物种名，且规范种名落库后按旧名查库必然落空，
        # 静默降级成"无库数据"模式。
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
                    extra_info = "\n\n[根据用户消息解析出的物种记录——请基于这些数据回答]:\n"
                extra_info += f'- 库内物种: {sp}'
                if sp != canon:
                    extra_info += f'（"{matched}" 的规范名）'
                else:
                    extra_info += f'（用户写法: "{matched}"）'
                extra_info += f' | {r.get("genus") or "属未知"} / {r.get("family") or "科未知"} | 基因组 {r.get("genome_length") or "?"} nt\n'
                c.execute("SELECT primer_type, COUNT(*) as cnt FROM primers WHERE species_name=? GROUP BY primer_type", (sp,))
                pt = dict(c.fetchall())
                c.execute("SELECT recommendation, COUNT(*) FROM validation v JOIN primers p USING(primer_id) WHERE p.species_name=? GROUP BY recommendation", (sp,))
                rt = dict(c.fetchall())
                extra_info += f"  引物类型: {pt}; 评分分布: {rt}\n"
                c.execute('''SELECT p.primer_type, p.fwd_sequence, p.rev_sequence, p.probe_sequence,
                                    p.product_size, p.gc_fwd, p.gc_rev, p.design_method,
                                    v.overall_score, v.recommendation
                             FROM primers p JOIN validation v USING(primer_id)
                             WHERE p.species_name=? ORDER BY v.overall_score DESC LIMIT 5''', (sp,))
                top_rows = [dict(x) for x in c.fetchall()]
                for t in top_rows:
                    extra_info += f"    [{t['primer_type']}] Fwd={t['fwd_sequence']} Rev={t['rev_sequence']}"
                    if t.get('probe_sequence'): extra_info += f" Probe={t['probe_sequence']}"
                    extra_info += f" | {t['product_size']}bp | GC={t.get('gc_fwd','')}/{t.get('gc_rev','')} | 评分={t['overall_score']} {t['recommendation']}\n"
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
                    # /virus/<slug>/ 或 /taxa/#species/<slug>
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
                    extra_info += (f"\n\n[页面当前物种: {_canon}（来自 {page_url}）"
                                   f"——用户说“这个病毒/它”时指它]\n")
            except Exception as e:
                app.logger.warning("[api/chat] page_url parse failed: %s", e)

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

        # 知识库接地（所有页面 persona 通用）：只调本机 RAG 服务的纯检索接口，
        # 不多花一次 LLM 调用，RAG 不可用时静默跳过。2026-10-12 升级：
        # limit 3→8、摘录 600→900 字符，并附带来源链接/年份供模型引用——
        # 与 /knowledge/query 同源的文档级 BM25 聚合检索。
        kb_info = ""
        try:
            rr = requests.get(KB_SEARCH_URL, params={"q": user_msg, "limit": 8}, timeout=8)
            if rr.status_code == 200:
                items = (rr.json() or {}).get("results") or []
                if items:
                    kb_info = "\n\n[知识库检索片段——回答病毒学内容时请以这些片段为准并标注来源]:\n"
                    for k, it in enumerate(items, 1):
                        frag = f"[{k}] ({it.get('source', '')}) {it.get('title', '')}: {(it.get('text') or '')[:900]}"
                        if it.get('url'):
                            frag += f" [链接: {it['url']}]"
                        elif it.get('year'):
                            frag += f" [年份: {it['year']}]"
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
            db_context += (f"\n\n[全站文献追踪站 (Literature Hub, /literature/)]: 收录 {lit['total']} 篇论文 ({lit['year_min']}–{lit['year_max']})，"
                           f"{lit['ai_pct']}% 已有 AI 摘要，覆盖 {lit['n_cat']} 个类别，最后更新 {lit['last_updated']}。"
                           f"周报月报与手动 PubMed 检索见 /literature/。")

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
                reply = f"API 错误 ({resp.status_code}): {resp.text[:200]}"
        except Exception as e:
            reply = f"连接失败: {str(e)[:200]}"

        # 只有模型正常作答时才附卡片，避免报错页旁边挂着看似成功的数据。
        return jsonify({"reply": reply, "blocks": blocks if ok else []})

    return app


def main():
    global DB_PATH
    parser = argparse.ArgumentParser(description="启动植物病毒引物数据库 Web 服务器")
    parser.add_argument("--host", default="0.0.0.0", help="监听地址")
    parser.add_argument("--port", type=int, default=5000, help="监听端口")
    parser.add_argument("--debug", action="store_true", help="调试模式")
    parser.add_argument("--db", default=str(DB_PATH), help="SQLite 数据库路径")
    args = parser.parse_args()
    DB_PATH = Path(args.db)

    if not DB_PATH.exists():
        print(f"⚠ 数据库不存在: {DB_PATH}")
        print("  请先运行: python step4_build_database.py")
        print("  或使用 --db 指定已有数据库路径")
        print("\n  将以空数据库模式启动 (功能受限)...")
        # 创建空数据库
        conn = sqlite3.connect(str(DB_PATH))
        conn.close()

    app = create_app()

    print(f"""
╔══════════════════════════════════════════════════════════════╗
║          植物病毒引物数据库 Web 服务器                          ║
║                                                              ║
║  URL: http://localhost:{args.port}                              ║
║  API: http://localhost:{args.port}/api/                         ║
║                                                              ║
║  页面:                                                        ║
║    /           — 首页 (概览 + 快速搜索)                         ║
║    /search     — 搜索引物                                     ║
║    /browse     — 浏览物种列表                                  ║
║    /species/X  — 物种详情 + 引物列表                            ║
║    /primer/ID  — 引物详情 + 验证结果                            ║
║    /download   — 下载数据                                     ║
║                                                              ║
║  API:                                                        ║
║    /api/species/<name>?format=json|fasta|csv                   ║
║    /api/primer/<id>?format=json|fasta                         ║
║    /api/search?q=<关键词>&type=PCR&recommendation=RECOMMENDED  ║
║    /api/all_primers?format=csv|fasta                          ║
║    /api/stats                                                ║
║    /api/database                                             ║
╚══════════════════════════════════════════════════════════════╝
    """)

    app.run(host=args.host, port=args.port, debug=args.debug)


if __name__ == "__main__":
    main()
