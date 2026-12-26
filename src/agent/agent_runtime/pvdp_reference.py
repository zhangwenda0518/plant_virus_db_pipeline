"""PVDP-specific, read-only metadata and QA helpers. No job actions."""
import csv
import json
import re
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from .envelope import ToolError, snapshot_date
from .public_view import DEFAULT_PUBLIC_BASE, normalize_public_base
from .registry import Tool


def norm(value):
    return ' '.join(str(value or '').casefold().split())


BUSINESS_NAMES = {
    'reference.names': ('名称映射表','病毒名称表','别名映射','病毒别名表','名称对照表'),
    'literature.curated': ('精选文献','深读文献','整理文献'),
    'literature.papers': ('文献表','文献总表','题录表','论文表','文献题录','文献数据库'),
    'gallery.photos': ('症状图片','症状照片','症状图','症状图库','病害照片'),
    'symptoms.table': ('症状记录','症状表','症状证据','症状描述'),
    'taxonomy.species': ('分类物种表','物种目录'), 'regulatory.status': ('监管清单','检疫清单'),
    'context.events': ('事件表','事件报道'), 'coverage.matrix': ('数据覆盖矩阵','覆盖率矩阵'),
    'evidence.records': ('证据表','证据记录'), 'reference.sequences': ('全库记录表','序列信息表'),
}


def business_context(question):
    text = norm(question).replace('精选文献表','精选文献')
    return [ds for ds, aliases in BUSINESS_NAMES.items() if ds in text or any(x in text for x in aliases)]


def annual_query(question):
    """Conservative grammar for a single publication year; never drop extra filters."""
    s = re.sub(r'[\s，、,。？?：:；;()（）`*]+', '', norm(question))
    s = s.replace('文献总表','literature.papers').replace('精选文献表','literature.curated').replace('文献表','literature.papers')
    years = re.findall(r'(?<!\d)(?:19|20)\d{2}(?!\d)',s)
    if len(years)!=1 or 'literature.papers' not in s or '去重' not in s:
        return None
    year=years[0]
    spec=dict(dataset='literature.papers',filters={'year':year},denominator='selected')
    s=s.replace(year+'年','').replace('year='+year,'').replace(year,'')
    if 'literature.curated' in s and 'pmid' in s and '交集' in s:
        spec.update(keys=['pmid'],compare='literature.curated')
    elif 'journal' in s and 'year' in s and '复合键' in s:
        relevant=re.findall(r'relevant(?:==|=|等于|为|是)([01])',s)
        if len(relevant)!=1:return None
        spec['filters']['relevant']=relevant[0]
        spec['keys']=['journal','year']
        s=re.sub(r'relevant(?:==|=|等于|为|是)[01]','',s)
    else:
        return None
    for term in ['literature.papers','literature.curated','journal','year','pmid','请','帮我','比较','统计','计算','对比','文献数量','文献数','筛选','两表','两个表','不同','组合数','复合键','去重','分母','说明','交集','并集','各自','独有','数量','精选文献','占比','记录数','记录','以及','按照','按','与','和','及','的','中','并','给出','分别','为','是多少']:
        s=s.replace(term,'')
    return spec if not s else None


def annual_summary(spec, text):
    import json
    result=json.loads(text)['data']
    meta, rows=result['meta'],result['data']
    if meta.get('recipe')!=dict(spec,rule='trim-v1'):
        return ''
    names=[spec['dataset']]+([spec['compare']] if 'compare' in spec else [])
    if [r['dataset'] for r in rows]!=names:return ''
    for r in rows:
        if not all(type(r[k]) is int and r[k]>=0 for k in ('selected','valid','distinct','missing','duplicates','table','denominator')):
            return ''
        if (r['selected']!=r['denominator'] or r['selected']>r['table'] or r['selected']!=r['valid']+r['missing']
                or r['valid']!=r['distinct']+r['duplicates']):return ''
    year=spec['filters']['year']
    a=rows[0]
    if len(rows)==2:
        b=rows[1]
        shared,left,right=(meta[k] for k in ('shared','left_only','right_only'))
        if (not all(type(n) is int and n>=0 for n in (shared,left,right)) or shared+left!=a['distinct'] or shared+right!=b['distinct']):return ''
        fraction=f"{shared:,} / {a['distinct']:,} = {100*shared/a['distinct']:.2f}%" if a['distinct'] else '分母为零，未计算'
        answer=(f"**{year} 年，按 PMID 去重后，两表共有 {shared:,} 个 PMID。**\n\n"
                '|数据集|当年题录|缺 PMID|不同 PMID|仅本表有|\n|---|---:|---:|---:|---:|\n'
                + '\n'.join(f"|{r['dataset']}|{r['selected']:,}|{r['missing']:,}|{r['distinct']:,}|{only:,}|" for r,only in [(a,left),(b,right)])
                +f"\n\n并集 **{shared+left+right:,}**。主表中入选精选库的占比（交集 / 主表不同 PMID）：**{fraction}**。PMID 数不是独立研究数。")
    else:
        answer=(f"**{year} 年，relevant={spec['filters']['relevant']} 筛得 {a['selected']:,} 条题录，按 (journal, year) 去重得到 {a['distinct']:,} 种组合。**\n\n"
                f"统计分母为筛选后的 **{a['denominator']:,}** 条，不是全年或全表题录。缺键 {a['missing']:,} 条，完整键 {a['valid']:,} 条；"
                f"相同组合的额外行 {a['duplicates']:,} 条。相同期刊同年发表多篇文章是正常现象，不表示题录重复。")
    return answer+'\n\n来源：PVDP · '+ '；'.join(r['dataset']+' 版本 '+str(r['cache_version']) for r in rows)+'。键去首尾空格、区分大小写，任一键为空的记录不参与去重。'


def count_intent(question):
    text = norm(question)
    names = business_context(text)
    annual = annual_query(text) if len(text)<=170 else None
    if annual:return annual
    if len(text)>170 or re.search(r'\d|附件|上传|筛选|图表|对比|分组|按年|指定|部分|其中|仅限|地区|期刊|doi|标题|上面|上述|刚才|上次|条件|这些|这批|年份|最近|去年|今年|导出|以及其他|相关性|relevant|限定|子集|交集|占比|分别|比较|引用|只看|只统计',text):
        return None
    if names==['reference.names'] and '物种' in text and re.search('为何|为什么|代表|等于|区别',text):
        return names[0]
    if names in (['literature.papers'],['literature.curated']) and 'pmid' in text and re.search('完整率|重复记录|缺失率',text):
        return names[0]
    return None


def count_summary(dataset, text):
    import json
    if isinstance(dataset,dict):
        return annual_summary(dataset,text)
    meta = json.loads(text).get('data',{}).get('meta',{})
    c = meta.get('full_counts') or {}
    expected_key = 'ictv_name' if dataset=='reference.names' else 'pmid'
    if c.get('dataset')!=dataset or norm(c.get('key'))!=expected_key or c.get('consistent') is False:
        return ''
    n,unique,missing,extra = (c.get(k) for k in ('rows','distinct','missing','duplicates'))
    if (not all(type(x) is int and x>=0 for x in (n,unique,missing,extra))
            or unique+missing+extra!=n or c.get('denominator',n)!=n):
        return ''
    source = '\n\n来源：PVDP '+dataset+' · 全表统计 · 版本 '+str(c.get('cache_version','—'))
    if dataset=='reference.names':
        return ('**名称映射行不是植物病毒物种。** 同一分类实体可能有通用名、缩写及历史异名。'
                f'\n\n全表 **{n:,}** 行，按 ICTV_Name 精确去重后为 **{unique:,}** 个不同标签，'
                f'相同标签的额外记录 **{extra:,}** 行，缺失 **{missing:,}** 行。'
                '\n\n标签数也不是植物病毒物种总数：还要限定植物病毒范围、分类阶元与版本，并处理异名及未定分类。'+source)
    pct = f'{(n-missing)*100/n:.2f}%' if n else '无可用分母'
    return (f'**PMID 完整率：{pct}**（非空 {n-missing:,} / 全表 {n:,} 条题录）。'
            f'\n\n|不同 PMID|缺失|重复键额外行|\n|---:|---:|---:|\n|{unique:,}|{missing:,}|{extra:,}|'
            '\n\n完整率只检查非空；重复数按 PMID 去首尾空格后精确计算。题录数不等于独立研究数：同一研究可能对应多篇论文，需另核对研究对象和数据来源。'+source)


_PLATFORM_NAME = r"(?:pvdp|pvdb|plant virus database platform|植物病毒数据库平台|植物病毒数据库)"
_PLATFORM_SELF_PATTERNS = (
    re.compile(r"(?:what\s+is|what's|tell me about|describe|introduce|overview of)\s+" + _PLATFORM_NAME + r"\b", re.I),
    re.compile(_PLATFORM_NAME + r"\s*(?:是什么|是做什么的|是啥|做什么的|简介|介绍|overview)", re.I),
    re.compile(r"(?:请\s*)?(?:简要|简单)?\s*(?:说明|介绍|解释|简述)\s*" + _PLATFORM_NAME, re.I),
    re.compile(_PLATFORM_NAME + r"\s*(?:怎么用|如何用|如何使用|怎么使用|怎么访问|如何访问|使用指南|how\s+to\s+use|how\s+to\s+access|quick\s+start|getting\s+started)", re.I),
    re.compile(r"(?:怎么用|如何使用|how\s+to\s+use|how\s+to\s+access)[^。？！?!\n]{0,16}" + _PLATFORM_NAME, re.I),
    re.compile(_PLATFORM_NAME + r"[^。？！?!\n]{0,16}(?:有哪些|有什么|包括哪些|包含哪些|几个)[^。？！?!\n]{0,8}(?:模块|功能|板块|部分|工具|modules|sections|tools|features)", re.I),
    re.compile(r"(?:what|which)\s+(?:modules|sections|tools|features)\s+(?:does|do|are\s+(?:in|on))\s+" + _PLATFORM_NAME, re.I),
)
_PLATFORM_VIRUS_STOP_RE = re.compile(
    r"(?:host\s+range|宿主范围|vector|媒介|primer|引物|sequence|序列|protein|蛋白|"
    r"structure|结构|taxonom|分类|文献|paper|disease|病害|symptom|症状|compound|化合物|"
    r"quarantine|检疫|outbreak|疫情|control|防控)", re.I)


def platform_self_answer(question, public_base="", data_version=""):
    """Deterministic answer for PVDP self-description / usage / module questions.

    Returns a dict ``{"topic", "answer", "links"}`` or ``None`` when the
    question is not a platform-introduction question.  The answer is built
    only from stable platform facts and the configured public base URL, never
    from an LLM call.
    """
    raw = " ".join(str(question or "").split())
    if not raw or len(raw) > 280:
        return None
    text = raw.strip()
    if not any(rx.search(text) for rx in _PLATFORM_SELF_PATTERNS):
        return None
    # Do not hijack factual virus/dataset questions that merely mention PVDP.
    if _PLATFORM_VIRUS_STOP_RE.search(text) and not re.search(
            r"(?:有哪些|哪些|几个|what|which)\s*(?:模块|功能|板块|modules|sections|tools|features)", text, re.I):
        return None
    base = normalize_public_base(public_base or DEFAULT_PUBLIC_BASE)
    version = str(data_version or snapshot_date())
    if re.search(r"模块|功能|板块|module|section|tool|feature", text, re.I):
        topic = "modules"
    elif re.search(r"怎么用|如何使用|怎么访问|how\s+to|use\s+it|quick\s+start|getting\s+started", text, re.I):
        topic = "usage"
    else:
        topic = "about"
    links = {
        "home": base + "/",
        "help": base + "/help/",
        "analyze": base + "/analyze/",
        "agent": base + "/agent/",
        "numbers": base + "/numbers.html",
        "api": base + "/api/v1",
        "mcp": base + "/help/mcp.html",
        "citation": base + "/citation.html",
    }
    zh = bool(re.search(r"[\u4e00-\u9fff]", text))
    if zh:
        intro = (
            "PVDP（Plant Virus Database Platform，植物病毒数据库平台）是一个开放的植物病毒数据与分析平台，"
            "整合参考序列与全量 GenBank 序列、分类、宿主与媒介、病害与症状照片、检疫/疫情/防控、"
            "文献知识、蛋白结构、引物和在线分析工具，并提供 REST API、MCP 与网页智能体访问。"
        )
        modules = (
            "主要模块：\n"
            "- 序列与结构：参考/全量序列、RNA 二级结构、蛋白结构与检测引物\n"
            "- 病毒与知识：病毒档案、分类与系统发育、文献追踪、RAG 知识问答\n"
            "- 病害与防控：宿主/媒介关联、病害与症状照片、检疫、疫情、防控与化合物\n"
            "- 分析与可视化：病毒鉴定、注释、结构/对接、进化、SDT、引物设计等在线工具\n"
            "- 数据与支持：下载、统计口径、任务中心、REST API、MCP 与 Agent 工作区"
        )
        usage = (
            "使用方式：\n"
            f"1. 在 {links['home']} 浏览或搜索病毒档案，或从 {links['help']} 查看入门与工具指南；\n"
            f"2. 在 {links['analyze']} 选择分析工具；在 {links['agent']} 用自然语言检索证据或规划分析；\n"
            f"3. 程序化访问使用只读 REST API {links['api']} 或托管 MCP（{links['mcp']}）。"
        )
        answer = (
            f"{modules}\n\n{intro}\n\n可核对站内链接：\n"
            f"- 平台首页：{links['home']}\n"
            f"- 使用帮助：{links['help']}\n"
            f"- 分析工作台：{links['analyze']}\n"
            f"- 智能体工作区：{links['agent']}\n"
            f"- 数据与统计口径：{links['numbers']}（当前数据版本：{version}）\n"
            f"- 只读 REST API：{links['api']}"
        ) if topic == "modules" else (
            f"{usage}\n\n{intro}\n\n可核对站内链接：\n"
            f"- 平台首页：{links['home']}\n"
            f"- 使用帮助：{links['help']}\n"
            f"- 分析工作台：{links['analyze']}\n"
            f"- 智能体工作区：{links['agent']}\n"
            f"- 数据与统计口径：{links['numbers']}（当前数据版本：{version}）\n"
            f"- 只读 REST API：{links['api']}"
        ) if topic == "usage" else (
            f"{intro}\n\n可核对站内链接：\n"
            f"- 平台首页：{links['home']}\n"
            f"- 使用帮助：{links['help']}\n"
            f"- 分析工作台：{links['analyze']}\n"
            f"- 智能体工作区：{links['agent']}\n"
            f"- 数据与统计口径：{links['numbers']}（当前数据版本：{version}）\n"
            f"- 只读 REST API：{links['api']}\n\n{modules}"
        )
    else:
        intro = (
            "PVDP (Plant Virus Database Platform) is an open-access plant virology data and analysis "
            "platform that integrates reference and full GenBank sequences, taxonomy, hosts and vectors, "
            "diseases and symptom photos, quarantine/outbreak/control records, literature knowledge, "
            "protein structures, primers and online analysis tools, with REST API, MCP and a web Agent."
        )
        modules = (
            "Main modules:\n"
            "- Sequences & Structures: reference/full sequences, RNA structures, protein structures and primers\n"
            "- Viruses & Knowledge: virus profiles, taxonomy and phylogeny, literature tracking and RAG Q&A\n"
            "- Diseases & Control: host/vector links, diseases and symptom photos, quarantine, outbreaks, control and compounds\n"
            "- Analysis & Visualization: identification, annotation, structure/docking, evolution, SDT and primer design tools\n"
            "- Data & Support: downloads, counting rules, Task Center, REST API, MCP and the Agent workspace"
        )
        usage = (
            "How to use:\n"
            f"1. Start at {links['home']} to browse or search virus profiles, or open {links['help']} for guides;\n"
            f"2. Choose a tool in {links['analyze']}, or use {links['agent']} for evidence retrieval and analysis planning;\n"
            f"3. For programmatic access use the read-only REST API at {links['api']} or hosted MCP ({links['mcp']})."
        )
        answer = (
            f"{modules}\n\n{intro}\n\nCheckable public links:\n"
            f"- Platform home: {links['home']}\n"
            f"- Help: {links['help']}\n"
            f"- Analysis workbench: {links['analyze']}\n"
            f"- Agent workspace: {links['agent']}\n"
            f"- Numbers and data edition: {links['numbers']} (current data edition: {version})\n"
            f"- Read-only REST API: {links['api']}"
        ) if topic == "modules" else (
            f"{usage}\n\n{intro}\n\nCheckable public links:\n"
            f"- Platform home: {links['home']}\n"
            f"- Help: {links['help']}\n"
            f"- Analysis workbench: {links['analyze']}\n"
            f"- Agent workspace: {links['agent']}\n"
            f"- Numbers and data edition: {links['numbers']} (current data edition: {version})\n"
            f"- Read-only REST API: {links['api']}"
        ) if topic == "usage" else (
            f"{intro}\n\nCheckable public links:\n"
            f"- Platform home: {links['home']}\n"
            f"- Help: {links['help']}\n"
            f"- Analysis workbench: {links['analyze']}\n"
            f"- Agent workspace: {links['agent']}\n"
            f"- Numbers and data edition: {links['numbers']} (current data edition: {version})\n"
            f"- Read-only REST API: {links['api']}\n\n{modules}"
        )
    return {"topic": topic, "answer": answer, "links": links, "data_version": version}


def qa_route(question, available):
    """Planning hints only. Never execute an action or grant a project capability."""
    text = norm(question)[:1500]
    rules = [
        (r'症状图|症状照片|症状记录|症状表|症状证据|symptom photos?|symptom images?', ('pvdp_visual_evidence',)),
        (r'名称映射表|完整率|病毒别名表', ('pvdp_dictionary',)),
        (r'预期输出|结果文件|输出文件|输出格式|报告各列|output files?|output formats?|report columns?',
         ('pvdp_output_guide', 'list_analysis_tools')),
        (r'全库去重|全表统计|复合键|跨表|交集|缺失率|重复记录|统计单位|统计口径|计数单位|counting unit|数据字典|筛选字段|主键|字段|列名|data dictionary|primary key|filterable|dataset columns?',
         ('pvdp_dictionary', 'api_catalog')),
        (r'stats\.dashboard|统计图|按发布年份|年度收录|按采集年份|长度分布|分子类型分布|前\s*20\s*个科|release year|length distribution|collection year',
         ('pvdp_dashboard',)),
        (r'简称|缩写|主名称|异名|中文名|别名|历史名称|abbreviation|alias|synonym',
         ('resolve_virus_name',)),
        (r'核验引用|核对引文|核对文献|验证文献|doi\b|pmid\b|verify citation',
         ('pubmed_fetch', 'crossref_get_work', 'openalex_get_work')),
        (r'全文|原文|段落|摘录|出处|full.?text|deep.?read|精读|机制|mechanism|how does|'
         r'综述|synthesis|evidence review|passage|excerpt',
         ('knowledge_search', 'literature_fulltext', 'knowledge_query')),
        (r'最新文献|近期论文|最新论文|文献综述|literature review|recent publications|pubmed',
         ('knowledge_search', 'literature_fulltext', 'knowledge_query', 'pubmed_search',
          'europepmc_search', 'openalex_search_works')),
        (r'病毒档案|数据库收录|virus profile|database coverage', ('virus_profile', 'api_catalog')),
    ]
    for pattern, tools in rules:
        if re.search(pattern, text):
            return [name for name in tools if name in available]
    return []


@lru_cache(maxsize=4)
def _registry_names(directory, stamp):
    # normalized name/alias -> PVDB-V id from the stable virus registry.
    if not stamp:
        return {}
    try:
        with open(Path(directory) / 'virus_registry.json', encoding='utf-8') as handle:
            doc = json.load(handle)
    except (OSError, ValueError, TypeError):
        return {}
    out = {}
    for key, val in (doc.get('by_name') or {}).items():
        if isinstance(val, str) and val:
            out[key] = val
    return out


@lru_cache(maxsize=2)
def _names(directory, stamps):
    by_key = defaultdict(set)
    labels = defaultdict(list)
    localized = defaultdict(list)
    with (directory / 'name_mapping.tsv').open(encoding='utf-8-sig', newline='') as handle:
        for row in csv.DictReader(handle, delimiter='\t'):
            species = row['ICTV_Name'].strip()
            key = norm(row['Lookup_Key'])
            if not species or not key:
                continue
            by_key[key].add(species)
            by_key[norm(species)].add(species)
            abbreviation = row['Abbreviation'].strip()
            if re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]{1,30}', abbreviation) and not abbreviation.islower():
                by_key[norm(abbreviation)].add(species)
            if row['Common_Name'] and key in (norm(species), norm(row['Common_Name'])):
                labels[species].append((key, row['Common_Name'], row['Abbreviation']))
    with (directory / 'virus_names_zh.tsv').open(encoding='utf-8-sig', newline='') as handle:
        for row in csv.DictReader(handle, delimiter='\t'):
            if row['Kind'] != 'species' or not row['Target']:
                continue
            target = row['Target'].strip()
            by_key[norm(row['Zh_Name'])].add(target)
            localized[target].append((row['Zh_Name'], norm(row['English_Key'])))
    return by_key, labels, localized


def identity(query, directory):
    """Disambiguate exact labels only; never collapse strains by fuzzy substring."""
    directory = Path(directory)
    try:
        stamps = tuple((directory / f).stat().st_mtime_ns for f in ('name_mapping.tsv', 'virus_names_zh.tsv'))
        by_key, labels, localized = _names(directory, stamps)
    except (OSError, KeyError, ValueError, csv.Error):
        return {}
    try:
        reg_stamp = (directory / 'virus_registry.json').stat().st_mtime_ns
    except OSError:
        reg_stamp = None
    registry = _registry_names(directory, reg_stamp)
    key = norm(query)
    matches = sorted(by_key.get(key, ()))
    if len(matches) > 1:
        return {'status': 'ambiguous', 'candidates': matches[:10], 'candidate_count': len(matches)}
    if not matches:
        return {}
    species = matches[0]
    variants = labels.get(species, [])
    zh = localized.get(species, [])
    primary = {en for _, en in zh}
    # Only prefer a bilingual common name corroborated by an English lookup row.
    verified = {(en, abbr) for k, en, abbr in variants if k == norm(en) and k in primary}
    mapping = {(en, abbr) for k, en, abbr in variants if k == norm(species)}
    if len(verified) == 1:
        en, abbr = next(iter(verified))
    elif len(mapping) == 1:
        en, abbr = next(iter(mapping))
        if re.search(r'\b(strain|isolate)\b', en, re.I):
            en, abbr = '', ''
    else:
        en, abbr = '', ''
    chinese = next((cn for cn, english in zh if english == norm(en)), '')
    kind = 'alias'
    for tag, name in [('species', species), ('common', en), ('abbreviation', abbr), ('chinese', chinese)]:
        if key == norm(name):
            kind = tag
            break
    result = {'status': 'exact', 'matched_as': kind, 'species': species, 'common_name': en,
              'abbreviation': abbr, 'chinese': chinese, 'source': 'reference.names / virus_names_zh'}
    vid = (registry.get(norm(species)) or registry.get(norm(key))
           or (registry.get(norm(en)) if en else None)
           or (registry.get(norm(abbr)) if abbr else None))
    if vid:
        result['virus_id'] = vid
    return result


def label_result(payload, query, directory, profile=False):
    info = identity(query, directory)
    if not info or not isinstance(payload, dict):
        return payload
    result = dict(payload, identity=info)
    if info.get('virus_id'):
        result['virus_id'] = info['virus_id']
    if profile and info['status'] == 'exact':
        latin = payload.get('ictv_species')
        if latin and norm(latin) != norm(info['species']):
            result['identity'] = dict(info, status='conflict', profile_species=latin)
        elif info['common_name'] and latin:
            result['original_label'] = payload.get('canonical')
            result['canonical'] = info['common_name']
            result['ictv_species'] = info['species']
    return result


def table(name, rows, notes, **extra):
    return {'meta': dict(dataset=name, total=len(rows), returned=len(rows), notes=notes, **extra), 'data': rows}


FIELD_NOTES = {
    'accession': 'Record identifier, not a distinct species or isolate.',
    'taxid': 'NCBI taxonomy identifier, not an ICTV species count.',
    'species_ictv': 'ICTV species label; distinguish missing assignments from absence.',
    'species_ncbi': 'NCBI species label; not interchangeable with ICTV assignments.',
    'segment': 'Segment label; records from the same isolate can share an isolate name.',
    'host': 'Recorded host label; a row alone does not establish an experimental association.',
    'family': 'Taxonomic family; check unassigned values before computing percentages.',
    'genus': 'Taxonomic genus, not a species identifier.',
    'doi': 'Publication identifier; normalize DOI prefixes before deduplication.',
    'pmid': 'PubMed citation identifier; not a count of independent studies.',
}


# Only declared meanings, not automatic translations of undocumented keys.
FIELD_ZH = {
    'accession':'数据库记录登录号，不等同于物种或分离物编号。','taxid':'NCBI 分类节点标识符，不能直接作为 ICTV 物种数。',
    'species_ictv':'按 ICTV 映射的物种名，未映射不代表不存在。','species_ncbi':'NCBI 物种名，与 ICTV 名称可能不同。',
    'segment':'分节段的记录标签；同一分离物可能对应多条记录。','segment_std':'平台标准化后的节段标签。',
    'host':'来源标注的寄主，单条元数据不等于实验确认。','family':'科级分类；统计时说明是否排除未归类项。',
    'genus':'属级分类；不能代替物种标识。','species':'物种标签；需结合本表分类来源去重。',
    'doi':'数字对象标识符，去重前统一大小写和网址前缀。','pmid':'PubMed 题录号，不等于独立研究数。',
    'lookup_key':'名称检索键；同一物种可有多条中英文名和别名。','ictv_name':'ICTV 物种名称，不是病毒通用名。',
    'common_name':'通用名称；历史记录也可能列有异名。','abbreviation':'缩写；同一缩写可能指向多个物种。',
    'ictv_id':'ICTV 分类标识符，区别于 NCBI TaxID。','name':'本条目的名称，未声明唯一性时不可作为主键。',
    'vmr_species':'ICTV VMR 对应物种名。','vmr_family':'VMR 科级分类。','vmr_genus':'VMR 属级分类。',
    'virus':'原表的病毒名称或标签，不一定是规范物种名。','virus_ictv':'病毒对应的 ICTV 名称。',
    'virus_ictv_name':'映射到的 ICTV 名称；结合匹配状态核对。','virus_canon':'平台统一后的病毒名称。',
    'virus_name':'来源中的病毒名称；不能直接据此计算独立物种数。','virus name(s)':'来源列出的病毒名，可包含多个名称。',
    'virus genbank accession':'来源关联的 GenBank 登录号。','strain':'株系标签；不是独立物种。',
    'length':'长度；单位依所在数据集，不将核酸和蛋白长度混合。','topology':'记录注明的拓扑类型。',
    'molecule_type':'记录注明的分子类型。','sequence_type':'记录的类型或来源分类，以表内枚举为准。',
    'nuc_completeness':'核酸记录的完整性标签，不等于样本质量评分。','nuc_completeness_old':'历史版本中的完整性标签。',
    'genbank_title':'GenBank 记录标题；标题文字不等于人工核验结论。','ncbi_status':'NCBI 记录状态。',
    'collection_date':'样本采集日期，可能仅精确到年；不等于发布日期。','release_date':'记录公开日期；不能作为采样日期。',
    'country':'记录关联的国家或地区；不代表当前分布。','country_iso3':'三字母地区代码。',
    'country_subdivision':'国家或地区下级行政区。','country_source':'国家或地区字段的判定来源。',
    'geo_location':'来源记录的地点描述。','geo_level':'地点信息的层级或精度。','isolation_source':'来源提供的分离材料描述，不等于确认寄主。',
    'year':'本条记录的年份，具体事件按表定义。','title':'条目标题。','abstract':'论文摘要，不是全文证据。',
    'journal':'发表期刊。','pub_date':'文献发表日期，注意在线与印刷日期差异。','first_author':'第一作者。',
    'authors':'署名作者列表；同名不代表同一人。','categories':'分类标签，可能多值。','added_date':'被平台收录的日期。',
    'associated_species':'关联的物种标签，不自动等同于实验证据。','relevant':'文献相关性标记。',
    'ai_done':'机器处理完成标记，不是人工审核结论。','_irrelevant_reason':'判为不相关的理由。','is_review':'是否为综述文献。',
    'photo_id':'图片条目标识符，照片数不等于独立样本数。','thumb':'缩略图引用。','full':'原图引用。',
    'caption':'图注或说明。','photographer':'摄影者署名。','hosts':'来源列出的寄主标签。','hosts_cn':'寄主中文名列表。',
    'hosts_latin':'寄主学名列表。','host_cn':'寄主中文名。','host_latin':'寄主学名。',
    'symptoms':'来源中的症状描述；单独不能确诊。','parts':'所述植物部位。','symptoms_std':'标准化症状标签。',
    'parts_std':'标准化植物部位标签。','evidence_grade':'来源证据分级，按本表规则解读。','verify_status':'当前核验状态。',
    'source':'数据来源；引用时保留版本与出处。','source_id':'来源标识符，可用于关联来源表。','source_name':'数据来源名称。',
    'source_url':'原始来源链接。','source_title':'来源标题。','source_strategy':'资料纳入或检索策略。',
    'confidence':'来源提供的置信等级，不直接视为概率。','confidence_score':'来源定义的置信评分，量纲以原表为准。',
    'evidence_type':'证据类别，区分原始观察、整理和预测。','quote':'用于核对的原文摘录。','review_status':'审核状态。',
    'review_reasons':'审核或复核理由。','authority':'发布或管理机构。','tier':'该来源的分层标记。',
    'jurisdiction_id':'司法辖区标识，不一定等同于国家。','jurisdiction_name':'司法辖区名称。','status_raw':'原始状态表述。',
    'status_group':'平台合并归类后的状态。','match_status':'名称映射的匹配状态。','list_name':'来源清单名称。',
    'eppo_code':'EPPO 标识代码，不是监管状态。','event_id':'事件记录标识；同一事件可能由多来源报道。',
    'event_type':'事件的分类。','date_published':'信息公开日期。','date_reported':'报告日期。','date_observed':'实际观察日期。',
    'homepage':'来源主页。','license_note':'使用许可说明。','last_run_at':'最近一次采集运行时间。','n_events':'事件记录数，不代表独立暴发数。',
    'protein_id':'蛋白记录编号，不等同于基因编号。','geneid':'基因标识符；需结合来源体系。','symbol':'基因符号。',
    'fullname':'来源中的完整名称。','canonical_function':'平台归一化的功能标签，不代表已实验验证。',
    'year_min':'覆盖年份下界。','year_max':'覆盖年份上界。','ref_records':'参考记录数。','n_countries':'按来源汇总的国家或地区计数。',
    'n_hosts_metadata':'来自记录元数据的寄主计数。','n_hosts_curated':'人工整理的寄主计数；与元数据可能重合。',
    'category':'来源分类标签，按具体表定义。','note':'备注或例外说明。','notes':'备注或限制说明。',
}
for rank, label in zip(('realm','subrealm','kingdom','subkingdom','phylum','subphylum','class','subclass','order','suborder','subfamily','subgenus'),
                       ('域','亚域','界','亚界','门','亚门','纲','亚纲','目','亚目','亚科','亚属')):
    FIELD_ZH[rank] = '分类阶元：' + label + '。'

FIELD_ZH.update({
    "accession_versioned": "带版本号的登录号；版本变化不能直接当作新增样本。",
    "species_canonical": "归一化后的物种标签。",
    "species_canonical_source": "物种名归一化的依据来源。",
    "sequence_md5": "记录内容摘要，不能作为样本编号。",
    "duplicate_group": "重复记录所属分组；组数与记录数不同。",
    "duplicate_of": "原表标注的重复关系所指记录。",
    "host_scope": "寄主信息的覆盖范围。",
    "plant_scope": "植物范围标记，未判定与明确排除须分开。",
    "canonical": "标准化后的名称或术语，定义随表而异。",
    "old_key": "历史映射键。",
    "taxids": "关联分类编号集合，可能一对多。",
    "ncbi_names": "关联的NCBI名称集合，可能包含异名。",
    "ref_complete": "参考数据中的完整性相关指标；与全库计数分开。",
    "in_primer_taxonomy": "是否纳入相应分类目录。",
    "primers_count": "对应目录的收录计数，不等于独立研究数。",
    "taxid_in_primer_db": "分类编号是否在对应资源中有匹配。",
    "in_vector_db": "是否被媒介库收录。",
    "in_photo_db": "是否被图片库收录。",
    "in_symptom_db": "是否被症状库收录。",
    "origin": "数据来源或原始归属，按各表定义。",
    "rank": "分类阶元。",
    "taxon_id": "分类单元标识，需核对来源体系。",
    "taxon": "分类单元标签。",
    "vmr_host_source": "VMR登记的寄主来源信息。",
    "in_strict_baseline": "是否纳入严格基准集。",
    "our_status": "平台内部判定状态。",
    "compare": "对照结果标记。",
    "suvtk_compare": "与外部分类结果的比较标记。",
    "suvtk_status": "外部数据来源登记的分类状态。",
    "suvtk_total": "外部统计的记录总量。",
    "suvtk_segmented": "外部统计中标为分节段的记录数量。",
    "suvtk_fraction": "外部统计的分节段比例表示。",
    "suvtk_fraction_num": "分节段比例的数值表示；需确认百分比尺度。",
    "suvtk_majoritysegment": "外部数据的多数类别判定。",
    "seqs": "来源表汇总的记录量，不是物种数。",
    "segmentation": "分节段状态标签。",
    "baltimore": "Baltimore分类标签，不是ICTV阶元。",
    "moltype": "分子类型标签。",
    "mol_consensus": "分子类型的汇总判定。",
    "seg_note": "分节段判定说明。",
    "mol_note": "分子类型判定说明。",
    "seg_confidence": "分节段判定的置信标签。",
    "seg_basis": "分节段分类的依据。",
    "baltimorecounts": "按Baltimore分类汇总的计数。",
    "classrecords": "分类依据所涉记录量。",
    "dataconsensus": "数据汇总得到的共识标签。",
    "family_baltimore": "科级Baltimore分类信息。",
    "final_baltimore": "最终采用的Baltimore分类标签。",
    "final_basis": "最终判定的来源或依据。",
    "ambiguous": "歧义标记，统计时应单列。",
    "conflict": "来源之间的冲突标记，不宜强制合并。",
    "genera": "属级汇总信息。",
    "ictv_genome": "ICTV记录的基因组类型。",
    "authoritative_baltimore": "来源表采用的权威分类标签。",
    "suvtk_pred": "外部来源预测标签，不是实测值。",
    "evidence": "证据摘要或来源标记。",
    "level": "来源定义的层级。",
    "num_hosts": "寄主计数，不等于独立观察次数。",
    "host_list": "寄主名称列表，可能有异名。",
    "host_range": "寄主范围汇总标签。",
    "evidence_doi": "关联证据文献的DOI，引用前需核对原文。",
    "lit_edge_count": "文献关联边数，不等于独立论文数。",
    "num_species": "物种计数，需注明分类版本。",
    "total_hosts": "寄主汇总数，跨组可能重复。",
    "count": "本组计数，单位由所在表决定。",
    "percentage": "表内百分比；未明确分母时不可跨表相加。",
    "type": "条目类型标签。",
    "num_seqs": "来源表统计的记录数。",
    "pair_id": "配对条目标识符。",
    "tile_id": "分区标识符。",
    "metric": "统计指标名；不应对不同指标直接求和。",
    "value": "当前指标或事实的值，单位随指标而变。",
    "method": "数据获取、分析或判定方法标签。",
    "code": "来源中的条目代码。",
    "virus_latin": "病毒拉丁名称标签。",
    "page": "来源页面引用。",
    "virus_raw": "未规范化的原始病毒名称。",
    "virus_orig": "原来源提供的病毒名。",
    "name_source": "名称采用的来源。",
    "entry": "来源中的条目或条目标识。",
    "entity_id": "实体标识符，需结合实体类型。",
    "entity_type": "实体类别。",
    "protein_name": "来源中的蛋白名称。",
    "organism": "关联生物名称。",
    "segments": "节段相关信息，按来源定义。",
    "host_family": "寄主科级分类。",
    "plant_group": "植物类群标签。",
    "loci": "位点数量，不代表独立样本数。",
    "genomes": "基因组汇总信息，不代表物种数。",
    "rna_loci": "来源表RNA类别位点计数。",
    "cauli_loci": "来源表Cauli类别位点计数。",
    "top_virus_families": "排名前列的病毒科，不是全部类别。",
    "virus_family": "病毒科名称。",
    "viral_family": "病毒科名称。",
    "genome_type": "基因组类型标签。",
    "host_families": "寄主科级汇总信息。",
    "top_hosts": "排名前列的寄主条目，并非完整清单。",
    "viral_supported_loci": "有病毒相关证据支持的位点计数。",
    "genetype": "基因类型标签。",
    "otherdesignations": "来源登记的其他名称。",
    "chromosome": "染色体标记。",
    "otheraliases": "其他别名集合。",
    "domaintype": "结构域类别。",
    "validated": "来源的验证状态；不自动等于人工核验。",
    "pvsirna_id": "数据集内条目标识符。",
    "plant_common": "植物通用名。",
    "plant_scientific": "植物学名。",
    "virus_abbr": "病毒缩写，可能有歧义。",
    "tissue": "来源标注的组织类别。",
    "mirna_id": "来源中的miRNA条目标识符。",
    "score": "来源评分；不同算法的分数不可直接比较。",
    "range": "来源定义的范围。",
    "alignment": "来源中的比对结果，不等于功能证据。",
    "pairs": "关联对汇总信息，不能当作实体数。",
    "virus_order": "病毒目级分类。",
    "virus_genus": "病毒属级分类。",
    "host_group": "寄主分组。",
    "host_order": "寄主目级分类。",
    "vector": "来源记录的媒介标签，需结合证据类型。",
    "mode": "关联方式标签。",
    "lineage": "层级分类路径。",
    "evidence_status": "证据核验状态。",
    "source_batch": "数据来源批次。",
    "vector_org": "来源中的媒介原名。",
    "modes": "关联方式集合。",
    "transmission": "传播相关文献描述或分类标签。",
    "ref_count": "关联参考文献计数，跨记录可能重复。",
    "refs": "来源文献列表。",
    "species_code": "来源定义的物种代码。",
    "species_name": "来源中的物种名称。",
    "virus_id": "来源中的病毒实体编号。",
    "host_species": "寄主物种名。",
    "host_common_name": "寄主通用名。",
    "taxonomy": "文献中涉及的分类信息。",
    "host_plant": "文献中标注的寄主植物。",
    "location": "文献记录的地点，不代表当前流行范围。",
    "sample_date": "样本采集时间，与发表日期不同。",
    "overview": "文献内容概述，并非原始证据。",
    "methods": "文献方法摘要。",
    "results": "文献结果摘要；需核对正文。",
    "discussion": "文献讨论摘要；区分推测和观察。",
    "genome_size": "文献报告的基因组大小，单位以原文为准。",
    "is_novel": "文献中涉及新发现的标记，不等于当前仍属首次。",
    "detection_technique": "文献涉及的检测技术类别。",
    "target_molecule": "文献中的目标分子标签。",
    "sensitivity": "文献报告的灵敏度，不能脱离评价条件比较。",
    "field_deployable": "来源对现场适用性的标注。",
    "resistance_gene": "文献涉及的抗性基因标签。",
    "gene_family": "文献中的基因家族。",
    "resistance_mechanism": "文献中的抗性机制描述。",
    "interaction_type": "相互作用类别。",
    "viral_factor": "文献涉及的病毒因素。",
    "host_factor": "文献涉及的寄主因素。",
    "defense_pathway": "文献提及的防御通路。",
    "control_strategy": "文献涉及的防控策略类别。",
    "method_category": "文献方法类别。",
    "efficacy": "文献报告的效果指标；需保留评价条件。",
    "vector_species": "媒介物种标签。",
    "vector_type": "媒介类型标签。",
    "transmission_mode": "来源标注的传播方式类别。",
    "application_type": "文献应用类别。",
    "application_advantage": "来源提及的应用优势，不等于独立验证。",
    "virus_groups": "文献涉及的病毒类群。",
    "ecosystem": "生态环境类别。",
    "sequencing_approach": "文献登记的测序方式类别。",
    "molecular_finding": "文献分子层面的发现摘要。",
    "phylogenetic_context": "文献中的分类与演化背景。",
    "relevance_score": "相关性评分，不是证据强度。",
    "relevance_level": "相关性等级。",
    "matched_topic": "匹配的主题标签。",
    "journal_quality": "期刊评价标签，不能代替研究质量评估。",
    "journal_jcr": "期刊JCR相关信息，需核对版本年份。",
    "keyword_hits": "关键词命中信息，不等于证据数量。",
    "abbrev": "来源中的简称。",
    "n_proteins": "蛋白条目计数，不等于结构模型数。",
    "acc": "来源登录号。",
    "product": "来源中的产物标签，按所在数据集解释。",
    "plddt": "预测结构的局部置信度指标，不代表实验验证。",
    "key": "表内检索键；唯一性以目录声明为准。",
    "clade": "分类分支标签。",
    "rvpsd_model": "RVPSD模型关联信息。",
    "afdb": "AlphaFold数据库关联信息。",
    "selffold": "自建预测结构关联信息。",
    "bfvd": "BFVD数据库关联信息。",
    "sources": "来源集合，可能重叠。",
    "pdb_ids": "PDB编号列表，同一蛋白可关联多个编号。",
    "rep_id": "代表条目标识符。",
    "n_models": "模型数量，不等于独立蛋白数量。",
    "n_pdb": "PDB覆盖的条目计数。",
    "n_afdb": "AFDB覆盖的条目计数。",
    "n_rvpsd": "RVPSD覆盖的条目计数。",
    "n_af3": "AF3来源覆盖的条目计数。",
    "n_esm": "ESM来源覆盖的条目计数。",
    "n_self": "自建来源覆盖计数。",
    "n_homology": "同源模型覆盖计数。",
    "n_own_structure": "来源定义的自身结构覆盖计数。",
    "n_bfvd_only": "仅BFVD覆盖的条目计数。",
    "n_any": "任一来源覆盖的条目计数，不能用各来源计数简单相加。",
    "n_none": "无来源覆盖的条目计数。",
    "own_pct": "自身结构覆盖百分比，分母以本组蛋白范围为准。",
    "any_pct": "任意来源覆盖百分比，不应直接平均各组百分比。",
    "uniprot": "UniProt关联信息。",
    "rvpsd": "RVPSD关联信息。",
    "pdb": "PDB关联信息。",
    "covered": "当前统计范围内是否有覆盖。",
    "rep_header": "代表记录的标题。",
    "rvpsd_hit": "RVPSD匹配信息，不等同于实验结构。",
    "n_full": "全库关联记录计数。",
    "n_complete": "完整性类别记录计数，不等于独立物种数。",
    "has_vector": "是否收录媒介信息。",
    "n_vector_rel": "媒介关系计数，可能涉及同一实体。",
    "n_vector_hosts": "媒介关系中的寄主计数。",
    "vector_sources": "媒介信息来源集合。",
    "primer_types": "引物库条目类型集合。",
    "structure_proteins": "有结构关联的蛋白信息。",
    "structure_sources": "结构信息来源集合。",
    "photos_count": "照片条目数，不代表独立观察次数。",
    "has_photo": "是否有图片记录。",
    "has_symptom": "是否有症状记录。",
    "has_dpv": "是否关联DPV资料。",
    "n_papers": "关联题录数量，同篇文献可能跨物种重复。",
    "n_epmc": "Europe",
    "has_epmc": "是否有Europe",
    "epmc_top_pmid": "排名靠前的Europe",
    "epmc_top_doi": "排名靠前的Europe",
    "in_pamirdb": "是否有对应库收录记录。",
    "missing_dims": "缺少资料的数据维度，不代表生物学不存在。",
    "priority_score": "来源定义的优先级评分，不是概率或风险等级。",
    "host_domain": "寄主所属范围标签。",
    "host_source": "寄主信息来源。",
    "vector_status": "媒介资料状态。",
    "has_vector_taxon": "是否具有媒介分类信息。",
    "structure_applicable": "结构资料是否适用于本条目的评价。",
    "symptom_candidate": "候选症状信息，不表示已核实。",
    "symptom_candidate_confidence": "候选资料的置信等级。",
    "symptom_candidate_n": "候选症状资料计数。",
    "symptom_candidate_needs_review": "候选资料是否需复核。",
    "symptom_candidate_needs_review_n": "待复核候选资料计数。",
    "evidence_count": "证据条目计数，不等于独立文献数。",
    "dims_present": "有资料的维度集合。",
    "n_dims_present": "有资料的维度计数。",
    "id": "条目标识符，作用域限本表。",
    "dimension": "证据所属数据维度。",
    "fact_type": "事实类别。",
    "host_status": "寄主资料状态。",
    "vector_taxon": "媒介分类标签。",
    "target_gene": "目标基因标签，不能视为已验证关系。",
    "strategy": "资料获取或判定策略。",
    "recon_note": "证据协调备注。",
    "status": "当前记录状态。",
    "review_flagged": "是否标记为待复核。",
    "reconciled": "来源之间的协调状态。",
    "check_species_in_quote": "物种名称是否命中引文的检查结果。",
    "check_value_in_quote": "记录值是否命中引文的检查结果。",
    "check_value_cover": "记录值覆盖检查结果。",
    "check_dimension": "证据维度检查结果。",
    "check_structure": "结构检查结果，含义依核验规则。",
    "detection_strength": "检测证据等级，不能直接解释为概率。",
    "in_plant_scope": "是否属于植物资料收录范围。",
    "applied_batch": "应用本次变更的批次。",
    "source_kind": "来源类别。",
    "access": "资料访问方式或权限标记。",
    "summary": "资料摘要，不是原始全文。",
    "pest_name_raw": "来源中的有害生物原名。",
    "host_name_raw": "来源中的寄主原名。",
    "country_raw": "来源中的原始国家或地区名。",
    "official": "官方来源标记，不等于已独立复核。",
    "date": "来源日期，具体事件以所在表为准。",
    "lang": "记录语言。",
    "revision": "修订版本或修订标记。",
    "first_seen_at": "平台首次见到记录的时间，不是首次发生时间。",
    "last_seen_at": "平台最后见到记录的时间，不是事件结束时间。",
    "cluster_key": "来源提供的聚类键，不保证同组必为同一事件。",
    "update_note": "更新说明。",
    "last_status": "最近一次更新状态。",
    "last_error": "最近一次更新错误信息，缺失不等于已验证成功。",
    "virus_name_raw": "来源中的病毒原名。",
    "section": "清单所属章节。",
    "coverage": "本表覆盖范围说明。",
    "region": "所属地区。",
    "_key": "来源汇总键。",
    "in_42fam": "是否纳入来源定义的42个科范围。",
    "evidence_tier": "证据层级，分类标准依来源。",
    "fold_class": "结构折叠类别。",
    "ec": "酶学分类编号，核对注释依据后使用。",
    "family_id": "该表家族编号，不等同于病毒科。",
    "function_source": "功能注释来源。",
    "structure_orphan": "来源定义的结构孤立标记。",
    "verbatim_function": "原始逐字功能注释。",
    "domain_architecture": "结构域组成注释。",
    "family_consensus": "家族层面的共识注释，不能直接视为单条实验证据。",
    "family_size": "家族成员数量。",
    "n_species": "物种计数，需核对分类版本。",
    "n_genera": "属计数。",
    "families": "科或家族汇总信息，按表解释。",
    "consensus_function": "汇总的共识功能标签。",
    "top_domains": "常见结构域摘要，并非完整列表。",
    "n_members_hyp": "标注为假定功能的成员计数。",
    "exemplar_key": "代表条目的检索键。",
    "exemplar_accession": "代表条目的登录号。",
    "exemplar_species": "代表条目的物种名。",
    "n": "表内计数，具体单位由分组决定。",
    "verbatim_normalized": "经格式规范化的原始术语。",
    "n_records": "记录条数，不等于独立实体数。",
    "verbatim": "来源中的原始表述。",
    "why": "原因或解释。",
    "signature": "来源中的特征签名。",
    "function_text": "功能描述文本。",
    "orf_id": "开放阅读框条目标识符。",
    "function_confidence": "功能注释置信等级，不是实验验证。",
    "domains": "结构域标签集合。",
    "naming_ref": "命名参考来源。",
    "is_gene_call": "来源中的基因判定标记。",
    "call_reason": "判定理由。",
    "selection": "选择依据或入选标签。",
    "ref_id": "参考条目标识符。",
    "accessions link": "关联登录号的链接。",
    "exemplar or additional isolate": "VMR中代表或附加条目的角色标记。",
    "virus isolate designation": "来源中的分离物名称标记。",
    "virus name abbreviation(s)": "来源登记的病毒名缩写，可能多值。",
    "virus family": "病毒科名。",
    "virus genus": "病毒属名。",
    "virus name": "病毒名称标签，不等同于物种名。",
    "virus taxid": "病毒分类编号。",
    "virus host": "原始记录中的寄主标签。",
    "virus transmission mode": "来源标注的传播类别。",
    "host taxid": "寄主分类编号。",
    "host source": "来源登记的寄主资料。",
    "vector order": "媒介目级分类。",
    "vector family": "媒介科级分类。",
    "vector genus": "媒介属级分类。",
    "vector taxid": "媒介分类编号。",
    "doi for validation virus transmission mode": "关联方式的佐证文献DOI，需复核原文。",
    "doi for validation virus-insect relationships": "关联关系的佐证文献DOI，需复核原文。",
    "genome coverage": "来源中的基因组覆盖情况标签，并非测序深度。",
    "genome": "基因组相关标签或记录标识，按所在表区分。",
    "isolate id": "来源中的分离物标识。",
    "isolate sort": "分离物显示排序值，不是计数。",
    "species sort": "物种显示排序值，不是计数。",
    "molecule_type2": "标准化分子类型标签。",
    "segment_std2": "统一后的节段类别标签。",
    "style": "来源中使用的命名样式。",
    "num_algorithms": "参与统计的算法数量，不是独立研究数。",
    "num_primers": "来源表的引物条目计数。",
    "consensus_detail": "多来源共识的明细，不等于验证证据。",
    "consensus_level": "共识等级，不是实验验证。",
    "vmr_species_matched_rows": "VMR按物种匹配到的行数，不是物种数。",
    "title_bipartite": "标题中的双组分标记，仅为文本线索。",
    "title_monopartite": "标题中的单组分标记，仅为文本线索。",
    "target_virus_id": "预测表关联的病毒编号。",
    "target_virus_name": "预测表关联的病毒名称。",
    "target_virus_family": "预测表关联的病毒科名。",
    "targeting_category": "预测条目的类别，不代表实验结果。",
    "targeting_status": "预测条目的状态。",
    "target_product": "关联的产物注释。",
    "seg_species_used": "实际纳入分组统计的物种数。",
    "nonseg_seqs": "非分节段类别的记录数。",
    "seg_seqs": "分节段类别的记录数。",
    "sequence": "来源记录的序列字段，不应当作实体标识。",
    "start": "起始坐标，坐标体系由原表定义。",
    "end": "终止坐标，端点是否包含需查看原表约定。",
    "strand": "方向标签。",
    "diamond_desc": "比对命中条目的描述。",
    "diamond_ref": "比对参考记录标识。",
    "diamond_pid": "比对一致性百分比，不代表功能验证。",
    "diamond_eval": "比对期望值，不是验证概率。",
    "alignment_length": "比对长度，单位以来源为准。",
    "best_identity": "来源表汇总的一致性指标。",
    "best_energy": "来源表汇总的能量评分，不跨算法直接比较。",
    "query_cover": "查询对象覆盖指标，比例尺度以原表为准。",
    "query_start": "查询侧起始坐标。",
    "query_end": "查询侧终止坐标。",
    "target_start": "目标侧起始坐标。",
    "target_end": "目标侧终止坐标。"
})
for label,title in [('host','寄主'),('vector','媒介'),('structure','结构'),('symptom','症状')]:
    FIELD_ZH[label+'_absence'] = title+'资料缺失状态，不表示实际不存在。'
    FIELD_ZH[label+'_confidence'] = title+'资料的置信标签，不直接当作概率。'
    FIELD_ZH[label+'_scope'] = title+'信息的覆盖范围。'
for suffix,title in zip('dpv geo host literature meta photo primer seq structure structure_applicable symptom vector vector_taxon'.split(),
                        'DPV 地理信息 寄主 文献 元数据 图片 引物库 序列记录 结构 适用结构 症状 媒介 媒介分类'.split()):
    FIELD_ZH['gap_'+suffix] = title+'资料的覆盖缺口标记，缺失不表示阴性。'
for prefix,title in [('nonseg_','非分节段记录'),('seg_genome_','分节段基因组'),('seg_','单个节段'),('seg_segmentsperspecies_','每物种节段数')]:
    for op,desc in [('avg','平均'),('min','最小'),('max','最大'),('median','中位')]:
        if prefix.endswith('species_') and op=='median':
            continue
        tail = {'seg_':'seglen', 'seg_segmentsperspecies_':''}.get(prefix,'len')
        FIELD_ZH[prefix+op+tail] = title+'的'+desc+('长度。' if tail else '值。')

FIELD_ZH.update({
    'by':'规范名称映射依据。','usa':'美国相关地区标记，历史来源可能为州缩写或国家标记，不能直接当作国家列。',
    'vm_sp':'信号肽特征注释。','vm_tm':'跨膜特征注释。','vm_cc':'卷曲螺旋注释。',
    'vm_dr':'无序区注释。','vm_ng':'N-糖基化特征注释。','vm_db':'二硫键特征注释。',
    'vm_profile':'特征注释配置标签，未运行不等于阴性。',
    'local_a':'本地A类别记录数。','local_b':'本地B类别记录数。','local_notag':'本地未标记类别记录数。',
    'cat_seg':'目录中标为分节段的记录数。','cat_nonseg':'目录中标为非分节段的记录数。',
    'vmr_e_components':'VMR代表条目的组分类别标签。',
    'num_algorithms':'来源统计的算法数量，不能当作独立实验证据数。',
    'mirna_seq':'来源的miRNA序列字段。','mirna_sequence':'来源的miRNA序列字段。',
    'target_sequence':'来源中的目标序列字段，不表示已验证关系。',
    'seed_perfect':'来源标记的完全匹配状态。','seed_perfect_wc':'来源报告的标准配对完整匹配标记。',
    'seed_wobble_count':'来源报告的摆动配对计数。','seed_quality_score':'来源定义的局部匹配质量评分。',
    'tile_start':'分区起始坐标。','tile_end':'分区终止坐标。','penalty':'来源定义的罚分，不能解释为概率。',
    'total_degeneracy':'来源汇总的简并度指标。','gc_fwd':'正向条目的GC指标。','gc_rev':'反向条目的GC指标。',
})
for prefix,title in [('fwd','正向条目'),('rev','反向条目'),('probe','探针条目')]:
    FIELD_ZH[prefix+'_seq'] = title+'的序列字段。'
    FIELD_ZH[prefix+'_tm'] = title+'的熔解温度记录值。'
    if prefix != 'probe':
        FIELD_ZH[prefix+'_start'] = title+'的起始位置。'
        FIELD_ZH[prefix+'_degeneracy'] = title+'的简并度指标。'
for prefix, suffixes in [('miranda','score energy gaps identity similarity mismatches'),
                         ('psrna','score energy alignment expectation inhibition cleavage'),
                         ('rnahybrid','alignment mfe seed')]:
    for suffix in suffixes.split():
        metric = {'score':'评分','energy':'能量值','gaps':'空位统计','identity':'一致性',
                  'similarity':'相似度','mismatches':'错配统计','alignment':'比对结果',
                  'expectation':'期望值','inhibition':'抑制分类','cleavage':'切割分类',
                  'mfe':'最小自由能','seed':'种子区信息'}[suffix]
        FIELD_ZH[prefix+'_'+suffix] = prefix+'预测输出中的'+metric+'，不代表实验验证。'

STAT_RULES = {
    'reference.names':'按物种统计应合并同一 ICTV_Name 的别名，缺失或歧义单列；别名覆盖率分母为限定范围内的不同物种。',
    'taxonomy.species':'按同一分类版本的 Species 去重，未定分类另列；各阶元占比应使用同一版本、同一筛选范围的物种数。',
    'literature.papers':'先按有效 PMID 去重；缺号时用规范化 DOI 辅助核对，双缺不得合为一条。文献比例以筛选后去重题录为分母。',
    'literature.curated':'按 PMID 合并同篇文章，缺失注释不是否定结论。主题占比以纳入的不同题录为分母，多标签可重叠。',
    'context.events':'按 event_id 统计报道；cluster_key 仅用于排查重复报道。未报日期单列；年度占比分母限定日期可用的报道。',
    'gallery.photos':'按 code 核对图片条目，缺署名不等于匿名授权。构成比以筛选后的不同图片条目为分母。',
    'evidence.records':'按 id 计证据，按来源另做去重。未复核不等于不可信；复核率以纳入审核范围的不同证据条目为分母。',
    'coverage.matrix':'按 ictv_name 统计不同物种；区分缺失、不适用和未评估。覆盖率分母为该维度适用的物种，注明未评估数。',
    'regulatory.status':'按 status_id 核对清单记录，同一物种可跨辖区重复。缺失不表示未受管制；辖区占比须明确所比较的辖区集合。',
    'regulatory.jurisdictions':'按 jurisdiction_id 核对辖区；缺少清单不等于没有规定。辖区覆盖率以明确纳入范围的不同辖区为分母。',
    'structures.uniprot.coverage':'不同结构来源有交集；按组以 n_proteins 为分母，分母为零不计算比例。跨组先核对蛋白是否重复。',
}

UNITS = {
    'reference.names':'名称映射行；同物种的多条别名不能直接加总为物种数。',
    'reference.sequences':'数据库记录；同一物种、分离物或不同节段可能含多条记录。',
    'reference.refseqs':'平台参考记录；不等于 NCBI RefSeq 来源记录数。',
    'taxonomy.species':'物种分类条目；按当前 ICTV 版本和分类标识核对。',
    'literature.papers':'题录行；按 DOI 或 PMID 去重，不代表独立证据条数。',
    'literature.curated':'整理后的文献条目；多条发现可能来自同一论文。',
    'gallery.photos':'照片条目，不等于独立样本数。',
    'symptoms.table':'症状描述条目，不能据此统计发病率。',
    'coverage.matrix':'数据覆盖条目，缺失表示当前未收录，不代表不存在。',
    'evidence.records':'证据记录，需区分来源、审核状态及重复引用。',
    'context.events':'事件报道，跨来源可能重复。',
    'regulatory.status':'辖区清单条目，不等于现有地理分布。',
}


@lru_cache(maxsize=128)
def _scan_counts(path, stamp, key):
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=3)) as db:
        columns = {row[1] for row in db.execute('PRAGMA table_info(t)')}
        if key not in columns:
            return db.execute('SELECT count(*) FROM t').fetchone()[0], None, None
        ident = '"'+key.replace('"','""')+'"'
        sql = ("SELECT count(*),count(v),count(DISTINCT v) FROM "
               "(SELECT NULLIF(trim(CAST("+ident+" AS TEXT)), '') AS v FROM t)")
        return db.execute(sql).fetchone()


def full_counts(record, directory=None, raise_errors=False):
    import sqlite3
    name = record['endpoint'].split('/api/v1/')[-1].replace('/', '.')
    if record.get('type')=='document' or not re.fullmatch(r'[a-zA-Z0-9_.-]+', name):
        return None
    root = directory or Path(__file__).resolve().parents[3] / 'src/web/api_gateway' / 'cache'
    path = root/('ds_'+name+'.db')
    key = 'ICTV_Name' if name=='reference.names' else record.get('pk')
    try:
        stat = path.stat()
        stamp = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
        total, valid, unique = _scan_counts(path, stamp, key)
        now = path.stat()
        if stamp != (now.st_mtime_ns, now.st_size, now.st_ino):
            return None
    except (OSError, sqlite3.Error):
        if raise_errors:
            raise
        return None
    return dict(dataset=name, rows=total, key=key if valid is not None else None,
                distinct=unique, missing=total-valid if valid is not None else None,
                duplicates=valid-unique if valid is not None else None,
                denominator=total, complete_pct=round(100*valid/total,2) if total and valid is not None else None,
                unit='ICTV labels' if name=='reference.names' else 'declared key values' if valid is not None else 'rows only',
                cache_version='%x-%x'%stamp[:2], catalog_rows=record.get('count'),
                consistent=record.get('count')==total if record.get('count') is not None else None)


def structured_counts(catalog, spec, directory=None):
    """Only count catalog keys/declared filter dimensions. No raw values leave the cache."""
    import sqlite3
    import time
    from contextlib import closing
    if not isinstance(spec, dict) or spec.get('rule') != 'trim-v1':
        raise ValueError('Expected trim-v1 recipe')
    tables = {r['endpoint'].split('/api/v1/')[-1].replace('/', '.'): r
              for m in catalog['modules'].values() for r in m['datasets'] if r.get('type') != 'document'}
    root = directory or Path(__file__).resolve().parents[3] / 'src/web/api_gateway' / 'cache'
    keys, filters = spec.get('keys'), spec.get('filters', {})
    if not isinstance(keys,list) or not 1<=len(keys)<=3 or not all(isinstance(k,str) for k in keys) or len(set(keys))!=len(keys):
        if not keys:
            raise ValueError('keys is required (1-3 column names) when filters/compare/denominator are supplied; call with dataset alone for schema/full_counts')
        raise ValueError('Select 1–3 distinct keys')
    if not isinstance(filters,dict) or len(filters)>4 or not all(isinstance(v,str) and 0<len(v)<=128 for v in filters.values()):
        raise ValueError('Expected up to four exact filters')
    denominator = spec.get('denominator','selected')
    if denominator not in ('selected','table'):
        raise ValueError('Unknown denominator')
    name, other = spec.get('dataset'), spec.get('compare')
    if other and frozenset((name,other)) not in (frozenset(('literature.papers','literature.curated')),
                                                 frozenset(('reference.sequences','reference.refseqs')),
                                                 frozenset(('reference.sequences','reference.complete'))):
        raise ValueError('No verified common key for these tables')
    if other and keys != (['pmid'] if name.startswith('literature.') else ['Accession']):
        raise ValueError('Use the common primary key')
    stamps, out = {}, []
    deadline=time.monotonic()+8
    with closing(sqlite3.connect(':memory:',uri=True)) as db:
        db.set_progress_handler(lambda: int(time.monotonic()>deadline),10000)
        for i, dataset in enumerate([name]+([other] if other else [])):
            if not isinstance(dataset,str) or dataset not in tables or not re.fullmatch('[a-zA-Z0-9_.-]+',dataset):
                raise ValueError('Unknown table')
            r=tables[dataset]
            allowed=set(r.get('filter') or [])
            if not set(filters)<=allowed or not set(keys)<=allowed|{r.get('pk')}|({'ICTV_Name'} if dataset=='reference.names' else set()):
                raise ValueError('Use only declared keys and filter fields shared by both tables')
            path=root/('ds_'+dataset+'.db')
            def stamp(p):
                st=p.stat()
                return (st.st_mtime_ns,st.st_size,st.st_ino)
            stamps[path]=stamp(path)
            alias='d'+str(i)
            db.execute('ATTACH DATABASE ? AS '+alias,(path.as_uri()+'?mode=ro',))
            columns={v[1] for v in db.execute('PRAGMA '+alias+'.table_info(t)')}
            if not set(keys+list(filters))<=columns:
                raise ValueError('Schema changed')
            def expr(k):
                return "NULLIF(trim(CAST("+chr(34)+k.replace('"','""')+chr(34)+" AS TEXT)), '')"
            fields=','.join(expr(k)+' AS k'+str(j) for j,k in enumerate(keys))
            where=' AND '.join(expr(k)+'=?' for k in filters) or '1'
            total=db.execute('SELECT COUNT(*) FROM '+alias+'.t').fetchone()[0]
            db.execute('CREATE TEMP TABLE a'+str(i)+' AS SELECT '+fields+' FROM '+alias+'.t WHERE '+where,
                       [v.strip() for v in filters.values()])
            valid=' AND '.join('k'+str(j)+' IS NOT NULL' for j in range(len(keys)))
            selected,n=db.execute('SELECT count(*),count(CASE WHEN '+valid+' THEN 1 END) FROM a'+str(i)).fetchone()
            db.execute('CREATE TEMP TABLE u'+str(i)+' AS SELECT DISTINCT * FROM a'+str(i)+' WHERE '+valid)
            distinct=db.execute('SELECT count(*) FROM u'+str(i)).fetchone()[0]
            den=total if denominator=='table' else selected
            out.append(dict(dataset=dataset,table=total,selected=selected,missing=selected-n,distinct=distinct,
                            duplicates=n-distinct,valid=n,denominator=den,valid_pct=round(n*100/den,4) if den else None,
                            cache_version='%x-%x'%stamps[path][:2]))
        result=dict(recipe=spec,results=out,rule='AND equality; trim ASCII spaces; NULL or blank in any key excluded; exact case; valid_pct = valid selected rows / denominator')
        if other:
            both=db.execute('SELECT count(*) FROM (SELECT * FROM u0 INTERSECT SELECT * FROM u1)').fetchone()[0]
            result.update(shared=both,left_only=out[0]['distinct']-both,right_only=out[1]['distinct']-both)
        if any(stamp(p)!=old for p,old in stamps.items()):
            raise ValueError('Cache changed during query; retry')
        return result


def _custom_endpoint_dictionary(catalog, dataset, api=None):
    """Schema/sample dictionary for a custom endpoint exposed by api_catalog()."""
    for record in catalog.get('custom_endpoints') or []:
        if not isinstance(record, dict):
            continue
        endpoint = str(record.get('endpoint') or '').strip()
        path = endpoint.split('/api/v1/')[-1].lstrip('/')
        if not path or '{' in path or '}' in path:
            continue
        name = path.replace('/', '.')
        if name != dataset:
            continue
        columns: List[str] = []
        sample_error = False
        if api is not None:
            try:
                sample = api.get_json(path, {'page_size': 1})
                data = sample.get('data') if isinstance(sample, dict) else None
                if isinstance(data, list) and data and isinstance(data[0], dict):
                    columns = list(data[0].keys())
                elif isinstance(data, dict):
                    columns = list(data.keys())
            except Exception:
                sample_error = True
        notes = ['Custom endpoint (not a paginated registered dataset). Columns are inferred '
                 'from one sample row when available; use dataset_query or fetch_document with '
                 'the endpoint path. Params and semantics are in the custom endpoint description; '
                 'query support varies by endpoint.']
        if sample_error:
            notes.append('Could not load a sample row; schema columns unavailable.')
        rows = [dict(field=c, primary_key=False, filterable=False, searchable=False,
                     meaning=FIELD_NOTES.get(c.lower()) or FIELD_ZH.get(c.lower(), ''),
                     meaning_zh=FIELD_ZH.get(c.lower(), '')) for c in columns]
        return table(name, rows, notes, module=dataset.partition('.')[0],
                     kind='custom_endpoint', custom_endpoint=True,
                     description=record.get('description'), endpoint=endpoint)
    return None


def dictionary(catalog, dataset, api=None):
    for module, group in catalog['modules'].items():
        for record in group['datasets']:
            name = record['endpoint'].split('/api/v1/')[-1].replace('/', '.')
            if name != dataset:
                continue
            columns = record.get('columns') or []
            pk = record.get('pk')
            notes = ['Rows here are schema fields, not dataset records. Empty meanings are undocumented.']
            if pk:
                notes.append('Declared primary key: '+pk+('. Not among displayed columns.' if pk not in columns else '.'))
            if len(set(columns)) != len(columns) or '' in columns:
                notes.append('Catalog contains repeated or unnamed display columns. Do not count them as distinct fields.')
            policy = STAT_RULES.get(name) or (
                ('以目录主键 '+pk+' 核对重复记录；缺键行单列。' if pk else '目录未声明主键，不推定单列唯一。') +
                '空值不可当作零或阴性。计算占比前须明确筛选范围、统计单位与缺失值处理；勿用分页行数作分母。')
            notes.append(policy)
            counts = full_counts(record)
            if counts:
                notes.append('Full local table; exact trimmed values, null/blank missing. No inferred entity deduplication. Check consistent before comparing versions.')
            rows = [dict(field=c, primary_key=bool(pk) and c == pk,
                         filterable=c in (record.get('filter') or []), searchable=c in (record.get('search') or []),
                         meaning=FIELD_NOTES.get(c.lower()) or FIELD_ZH.get(c.lower(), ''),
                         meaning_zh=FIELD_ZH.get(c.lower(), '')) for c in columns]
            return table(name, rows, notes, declared_primary_key=pk, pk_visible=bool(pk and pk in columns),
                         full_counts=counts, distinct_named_fields=len(set(columns)-{''}), statistics_policy=policy,
                         counting_unit=UNITS.get(name), documented_fields=sum(bool(r['meaning_zh']) for r in rows),
                         module=module, record_count=record.get('count'), kind=record.get('type', 'table'),
                         description=record.get('description'), endpoint=record['endpoint'])
    custom = _custom_endpoint_dictionary(catalog, dataset, api=api)
    if custom is not None:
        return custom
    known = []
    for module, group in (catalog.get('modules') or {}).items():
        for record in group.get('datasets') or []:
            name = str(record.get('endpoint') or '').split('/api/v1/')[-1].replace('/', '.')
            if name:
                known.append(name)
    for record in catalog.get('custom_endpoints') or []:
        if not isinstance(record, dict):
            continue
        path = str(record.get('endpoint') or '').split('/api/v1/')[-1].lstrip('/')
        if path and '{' not in path and '}' not in path:
            known.append(path.replace('/', '.'))
    needle = str(dataset or '').lower()
    near = [x for x in sorted(set(known)) if needle and (needle in x.lower() or x.lower().endswith(needle.split('.')[-1]))][:8]
    hint = (' Similar available ids: ' + ', '.join(near) + '.') if near else ''
    raise ToolError('invalid_arguments', 'Unknown dataset. Check the current api_catalog.' + hint)


SERIES = {'sequenceTypes': 'source', 'releaseYears': 'year', 'collectionYears': 'year',
          'topFamilies': 'family', 'lengthBins': 'length_bin', 'moleculeTypes': 'molecule_type'}


def dashboard(doc, scope, series):
    block = doc.get(scope) or {}
    pairs = block.get(series)
    if not isinstance(pairs, list) or not pairs:
        raise ToolError('missing_series', 'Dashboard does not supply this series')
    rows = []
    for pair in pairs:
        if not isinstance(pair, list) or len(pair) != 2 or type(pair[1]) is not int or pair[1] < 0:
            raise ToolError('invalid_series', 'Unexpected dashboard count format')
        rows.append({SERIES[series]: str(pair[0]), 'count': pair[1]})
    total = (block.get('kpis') or {}).get('sequences')
    subtotal = sum(row['count'] for row in rows)
    note = 'Counts are records, not species. Group subtotal: %s; scope records: %s.' % (subtotal, total)
    if series == 'topFamilies' or subtotal != total:
        note += ' Partial breakdown; do not infer the full distribution.'
    return table('stats.dashboard.' + scope + '.' + series, rows, [note],
                 record_count=total, group_sum=subtotal, generated_at=doc.get('generated_at'),
                 chart='line' if SERIES[series] == 'year' else 'bar')


def register_reference(registry, api, schema, data_dir=None):
    def register(name, title, props, handler, required=None):
        registry.register(Tool(name=name, title=title, description=title,
                               input_schema=dict(type='object', properties=props,
                                                 required=list(props) if required is None else list(required),
                                                 additionalProperties=False), handler=handler))

    def visual_records(args, ctx):
        photos = args['kind']=='photos'
        query = args['name'].strip()
        if not query:
            raise ToolError('invalid_arguments','A public virus name is required')
        match = identity(query, data_dir) if data_dir else {}
        if match.get('status')=='ambiguous':
            raise ToolError('ambiguous','Use the full name: '+', '.join(match['candidates']))
        fields = ('photo_id','virus','source','thumb','full','caption','photographer','page','hosts','parts_std','symptoms_std','code') if photos else (
            'virus','source','entry','host_cn','host_latin','parts_std','symptoms_std','symptoms','parts','evidence_grade','verify_status')
        endpoint = 'gallery/photos' if photos else 'symptoms/table'
        candidates = [match.get('species'),query] if photos else [query,match.get('abbreviation'),match.get('common_name'),match.get('species')]
        for label in dict.fromkeys(s for s in candidates if s):
            result = api.get_json(endpoint, {'virus_ictv' if photos else 'virus':label,'page':args.get('page',1),'page_size':6})
            if result.get('meta',{}).get('total'):
                break
        meta = dict(result.get('meta') or {})
        rows = [{f:r.get(f) for f in fields} for r in result.get('data',[])[:6]]
        meta.update(dataset=endpoint.replace('/','.'),returned=len(rows),matched_label=label,
                    notes=['精确标签：'+label+' · 单一名称下的记录，非独立样本，不能据图确诊。'])
        ctx.source='PVDP '+meta['dataset']
        return {'meta':meta,'data':rows}

    registry.register(Tool(name='pvdp_visual_evidence',title='PVDP photo and symptom evidence',
        description='Retrieve attributed PVDP symptom photos (photos) or symptom descriptions (symptoms) by exact public virus name; six per page. Review source and evidence labels, not diagnosis.',
        input_schema=dict(type='object',properties={'name':dict(type='string',minLength=1,maxLength=140),
                          'kind':dict(type='string',enum=['photos','symptoms']),'page':dict(type='integer',minimum=1,maximum=2000)},
                          required=['name','kind'],additionalProperties=False),handler=visual_records))

    def outputs(args, ctx):
        tool = tools[args['tool']]
        rows = [dict(file=item.get('file'), format=item.get('kind'), columns=item.get('columns') or [],
                     description=item.get('description_zh') or item.get('description'))
                for item in tool.get('outputs', []) if isinstance(item, dict)]
        ctx.source = 'PVDP analysis_tools.json'
        ctx.snapshot = schema.get('data_version') or ctx.snapshot
        return table('output guide · ' + args['tool'], rows, ['Expected outputs only. Not proof a job ran.'],
                     help_url=tool.get('help_url'), tool_name=tool.get('name'), generated_at=schema.get('generated'))

    def stats(args, ctx):
        result = dashboard(api.get_json('stats/dashboard'), args['scope'],
                           args.get('series') or 'sequenceTypes')
        ctx.source = 'PVDP stats/dashboard'
        ctx.snapshot = str(result['meta'].get('generated_at') or '')[:10] or ctx.snapshot
        return result

    tools = {t['id']: t for t in schema.get('tools', []) if isinstance(t, dict) and t.get('id')}
    def describe(args, ctx):
        catalog=api.get_json('')
        def _dict(name):
            try:
                return dictionary(catalog, name, api=api)
            except TypeError as exc:
                if 'api' not in str(exc):
                    raise
                return dictionary(catalog, name)
        if set(args)=={'dataset'}:
            return _dict(args['dataset'])
        if not args.get('keys'):
            out = _dict(args['dataset'])
            if isinstance(out, dict):
                out = dict(out)
                out['notice'] = ('keys is required for structured counts; filters/compare/denominator '
                                 'were ignored. Call again with keys=[...] (1-3 column names).')
            return out
        spec=dict(args,rule='trim-v1')
        if isinstance(spec.get('keys'), list):
            seen=[]
            for key in spec['keys']:
                if key not in seen:
                    seen.append(key)
            spec['keys']=seen
        try:
            report=structured_counts(catalog,spec)
        except (TypeError,ValueError) as err:
            raise ToolError('invalid_arguments',str(err))
        ctx.source='PVDP full table · trim-v1'
        return table(args['dataset'], report.pop('results'), [report['rule']], **report)

    registry.register(Tool(name='pvdp_dictionary',title='PVDP schema and structured counts',
        description='Use dataset alone for schema and full_counts. For structured counts you MUST supply keys (1-3 pk/filter fields); filters (up to four exact field:value strings, AND), compare and denominator are applied only when keys is present. Compare literature.papers with literature.curated by pmid or reference.sequences with reference.refseqs or reference.complete by Accession. Report shared/left_only/right_only, never infer species from rows.',
        input_schema=dict(type='object',required=['dataset'],additionalProperties=False,properties={
            'dataset':dict(type='string',minLength=3,maxLength=120),
            'keys':dict(type='array',minItems=1,maxItems=3,items=dict(type='string')),
            'filters':dict(type='object',additionalProperties=dict(type='string')),
            'compare':dict(type='string'), 'denominator':dict(type='string',enum=['selected','table'])}),handler=describe))
    register('pvdp_output_guide', 'Explain expected output files and columns without submitting an analysis.',
             {'tool': dict(type='string', enum=sorted(tools))}, outputs)
    register('pvdp_dashboard', 'Use actual PVDP precomputed record counts for plots. full=all, ref=reference only. series defaults to sequenceTypes.',
             {'scope': dict(type='string', enum=['full', 'ref']), 'series': dict(type='string', enum=list(SERIES))}, stats,
             required=['scope'])
