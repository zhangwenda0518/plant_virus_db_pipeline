# -*- coding: utf-8 -*-
"""Plant Virus DB — MCP server（Model Context Protocol）。

把 /api/v1/ 只读 REST API 与 /api/agent/* 受控智能体端点包装成 10 个
面向 LLM 的工具，供 AI 助手（Claude Desktop / ZCode / Cursor 等）直接
查询全站数据、起草/执行受控任务，并读取脱敏审计日志。

传输：
  stdio（默认）—— 本地接入 Claude Desktop / ZCode 等桌面客户端：
      python mcp_server.py
      （env: PVDB_API_URL 默认 http://39.106.101.94/api/v1）
  streamable-http —— 服务器侧远程托管：
      PVDB_MCP_TRANSPORT=streamable-http PVDB_MCP_PORT=5020 python mcp_server.py

设计原则：不把 85 个端点逐个暴露成工具（会淹没模型上下文），而是
「1 个目录工具 + 2 个通用查询工具 + 3 个高频专用工具 + 4 个智能体工具」，
工具 docstring 即模型可见的使用说明。
"""
import json
import os

import requests
from mcp.server.fastmcp import FastMCP

API_URL = os.environ.get('PVDB_API_URL', 'http://39.106.101.94/api/v1').rstrip('/')
TIMEOUT = 60
MAX_CHARS = 60_000          # 单次返回给模型的上限，超出截断
DEFAULT_PAGE = 20
MAX_PAGE = 100              # MCP 场景收窄，避免撑爆上下文

mcp = FastMCP('plant-virus-db')


# ---------------------------------------------------------------------------
# HTTP 基础
# ---------------------------------------------------------------------------

def _get(path, params=None):
    """GET API_URL/path；非 200 抛 RuntimeError（MCP 会把异常文本返回给模型）。"""
    url = '%s/%s' % (API_URL, path.lstrip('/'))
    try:
        r = requests.get(url, params=params or {}, timeout=TIMEOUT,
                         headers={'Accept': 'application/json'})
    except requests.RequestException as e:
        raise RuntimeError('API unreachable at %s (%s). Is the api-gateway up?' % (url, e))
    if r.status_code == 404:
        raise RuntimeError('404 not found: %s. Call api_catalog() for valid endpoints.' % url)
    if r.status_code == 429:
        raise RuntimeError('429 rate limited (120 req/min per IP). Wait a few seconds and retry.')
    if r.status_code != 200:
        raise RuntimeError('HTTP %s from %s: %s' % (r.status_code, url, r.text[:300]))
    return r.json()


# ---------------------------------------------------------------------------
# 受控智能体端点（/api/agent/*）—— 不在 /api/v1 下
# ---------------------------------------------------------------------------

def _site_base():
    """站点根：由 API_URL 去掉末尾 /api/v1 或 /api 得到。

    PVDB_API_URL 是数据 API 地址（默认 http://39.106.101.94/api/v1）；
    智能体端点是同主机的 /api/agent/*，因此需要回退到站点根：
      http://host/api/v1 -> http://host
      http://host/api    -> http://host
      http://host        -> http://host
    """
    base = API_URL.rstrip('/')
    if base.endswith('/api/v1'):
        return base[:-len('/api/v1')].rstrip('/')
    if base.endswith('/api'):
        return base[:-len('/api')].rstrip('/')
    return base


def _http_error(response, url):
    """把非 200 响应转成可读 RuntimeError；不回显请求体/序列。"""
    detail = ''
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict):
        detail = body.get('error') or body.get('message') or body.get('code') or ''
    detail = ' '.join(str(detail).split())[:300]
    return RuntimeError('HTTP %s from %s: %s'
                        % (response.status_code, url,
                           detail or response.reason or 'request failed'))


def _site_get(path, params=None, timeout=TIMEOUT):
    """GET 站点根下的路径（如 /api/agent/log）。"""
    url = '%s/%s' % (_site_base(), path.lstrip('/'))
    try:
        r = requests.get(url, params=params or {}, timeout=timeout or TIMEOUT,
                         headers={'Accept': 'application/json'})
    except requests.RequestException as e:
        raise RuntimeError('Agent service unreachable at %s (%s). '
                           'Is the primer web server up?' % (url, e))
    if r.status_code == 404:
        raise RuntimeError('404 not found: %s. The agent endpoints (/api/agent/*) '
                           'are served by the primer web app, not the /api/v1 gateway.' % url)
    if r.status_code == 429:
        raise RuntimeError('429 rate limited (120 req/min per IP). Wait a few seconds and retry.')
    if r.status_code != 200:
        raise _http_error(r, url)
    try:
        return r.json()
    except ValueError:
        raise RuntimeError('Non-JSON response from %s.' % url)


def _post_json(path, payload, timeout=TIMEOUT):
    """POST JSON 到站点根下的路径（如 /api/agent/plan）。

    错误信息只包含 HTTP 状态与服务端 error/message 字段，绝不回显
    payload（payload 里可能含用户 FASTA 序列）。
    """
    url = '%s/%s' % (_site_base(), path.lstrip('/'))
    try:
        r = requests.post(url, json=payload, timeout=timeout or TIMEOUT,
                          headers={'Accept': 'application/json'})
    except requests.RequestException as e:
        raise RuntimeError('Agent service unreachable at %s (%s). '
                           'Is the primer web server up?' % (url, e))
    if r.status_code == 404:
        raise RuntimeError('404 not found: %s. The agent endpoints (/api/agent/*) '
                           'are served by the primer web app, not the /api/v1 gateway.' % url)
    if r.status_code == 429:
        raise RuntimeError('429 rate limited (120 req/min per IP). Wait a few seconds and retry.')
    if r.status_code != 200:
        raise _http_error(r, url)
    try:
        return r.json()
    except ValueError:
        raise RuntimeError('Non-JSON response from %s.' % url)


def _cap(payload):
    """dict → 紧凑 JSON 文本；超长截断并注明。"""
    text = json.dumps(payload, ensure_ascii=False, default=str,
                      separators=(',', ':'))
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + ' …[truncated %d chars; narrow your query with page_size/filters/fields]' \
            % (len(text) - MAX_CHARS)
    return text


# ---------------------------------------------------------------------------
# 工具 1：目录 —— 模型的入口
# ---------------------------------------------------------------------------

@mcp.tool()
def api_catalog(module: str = None) -> str:
    """List every queryable dataset and document endpoint of the Plant Virus DB API.

    ALWAYS call this first to discover valid dataset ids (format "module.name",
    e.g. "reference.sequences", "primers.catalog", "associations.pairs").

    Args:
        module: optional filter to one module name (reference, taxonomy, hosts,
            primers, gallery, symptoms, compounds, stats, geo, eve, genes,
            associations, network, vectors, pamir, literature, phylo,
            structures, proteomes). Omit for all modules.

    Returns per-dataset: endpoint, row count, columns, filterable columns,
    searchable columns and primary key.
    """
    cat = _get('')
    if module:
        modules = cat.get('modules', {})
        if module not in modules:
            raise RuntimeError('unknown module %r. Valid: %s'
                               % (module, ', '.join(sorted(modules))))
        cat = {**cat, 'modules': {module: modules[module]}}
    return _cap(cat)


# ---------------------------------------------------------------------------
# 工具 2/3：通用查询（覆盖全部 47 个数据集）
# ---------------------------------------------------------------------------

@mcp.tool()
def dataset_query(dataset: str, filters: dict = None, q: str = None,
                  page: int = 1, page_size: int = DEFAULT_PAGE,
                  sort: str = None, order: str = None, fields: str = None) -> str:
    """Query any dataset with filtering, fuzzy search, sorting and pagination.

    Args:
        dataset: dataset id from api_catalog(), e.g. "reference.sequences",
            "primers.catalog", "associations.pairs", "genes.vsirna".
        filters: exact-match filters keyed by canonical column name — lowercase,
            spaces/symbols → underscore, e.g. {"family": "Potyviridae"},
            {"virus_family": "Potyviridae", "host": "Solanum tuberosum"}.
            A list value means OR: {"host": ["Zea mays", "Oryza sativa"]}.
            "true"/"false" works for flag columns.
        q: fuzzy substring search over the dataset's search columns.
        page: 1-based page number.
        page_size: rows per page (default 20, max 100 in MCP).
        sort: column name; order: "asc" (default) or "desc".
        fields: comma-separated columns to return, e.g. "Accession,Species_NCBI".

    Returns {"meta": {total, page, page_size, pages, notes}, "data": [...]}.
    Unknown filters are ignored and reported in meta.notes (not an error).
    Note: species columns hold ICTV canonical names — resolve common names
    with resolve_virus_name() first, or just use q=.
    """
    size = max(1, min(MAX_PAGE, int(page_size)))
    params = {'page': max(1, int(page)), 'page_size': size}
    if q:
        params['q'] = q
    if sort:
        params['sort'] = sort
    if order:
        params['order'] = order
    if fields:
        params['fields'] = fields
    for k, v in (filters or {}).items():
        params[k] = v          # list 值由 requests 展开为重复参数 → API 端 OR 语义
    module, _, name = dataset.partition('.')
    if not name:
        raise RuntimeError('dataset must be "module.name", e.g. "reference.sequences". '
                           'Call api_catalog() for the full list.')
    return _cap(_get('%s/%s' % (module, name), params))


@mcp.tool()
def get_record(dataset: str, key: str) -> str:
    """Fetch one full record by its primary key.

    Args:
        dataset: dataset id with a pk, e.g. "reference.refseqs".
        key: pk value — accessions include the version, e.g. "NC_001926.1".

    Example: get_record("reference.refseqs", "MW080369.1")
    """
    module, _, name = dataset.partition('.')
    if not name:
        raise RuntimeError('dataset must be "module.name". Call api_catalog() first.')
    return _cap(_get('%s/%s/%s' % (module, name, key)))


# ---------------------------------------------------------------------------
# 工具 4：文档 / 自定义端点（stats、EVE、进化树、化合物详情……）
# ---------------------------------------------------------------------------

@mcp.tool()
def fetch_document(path: str, pretty: bool = False) -> str:
    """Fetch a raw JSON document or custom endpoint — anything under /api/v1/ that is
    NOT a paginated dataset.

    Typical paths:
      "stats/platform"            15 platform headline stats
      "stats/dashboard"           reference-DB KPIs & distributions
      "eve/landscape"             EVE overview (150k loci)
      "eve/phylo"                 EVE RT phylogeny + Newick
      "phylo/taxonomy"            ICTV taxonomy tree (22k nodes)
      "phylo/molecular/Potyviridae"   molecular trees of one family
      "network/graph"             full virus-vector-host network
      "compounds"                 antiviral compound list (1,670)
      "compounds/emetine"         one compound with full evidence
      "pamir/genomes/NC_116488"   one viral genome with gene annotation
      "structures/rvpsd/species/<name>"   species + protein models
      "literature/years/2024"     curated papers of one year
      "openapi.json"              machine-readable API spec

    Paginated tables should use dataset_query() instead.
    """
    return _cap(_get(path, {'pretty': '1'} if pretty else None))


# ---------------------------------------------------------------------------
# 工具 5/6：高频专用
# ---------------------------------------------------------------------------

@mcp.tool()
def global_search(q: str, record_type: str = None, limit: int = 20) -> str:
    """Global cross-module keyword search over 31,568 curated index records.

    Best first move for an exploratory question ("what do you have about X?").
    Each hit carries the record type and deep links into the website.

    Args:
        q: search text, e.g. "tylcv", "mosaic", "NLR".
        record_type: optional filter — gene | paper | virus | compound |
            structure | host | pamir | photo | family | module | primer.
        limit: max hits (default 20, max 100 in MCP).
    """
    return _cap(_get('search', {'q': q, 'type': record_type,
                                'limit': max(1, min(100, int(limit)))}))


@mcp.tool()
def suggest(q: str, record_type: str = None, limit: int = 10) -> str:
    """Heuristic as-you-type completion (name suggestions) over the global index.

    Returns ranked candidate names while typing: exact > prefix > word-start >
    substring > alias (acronyms like "CTV") > fuzzy spell-correction. Use it to
    expand an incomplete or misspelled organism name before calling global_search
    or resolve_virus_name.

    Args:
        q: typed text so far, e.g. "tomato spo", "CTV", "poty".
        record_type: optional filter — gene | paper | virus | compound |
            structure | host | pamir | photo | family | module | primer.
        limit: max suggestions (default 10, max 30).
    """
    return _cap(_get('suggest', {'q': q, 'type': record_type,
                                 'limit': max(1, min(30, int(limit)))}))


@mcp.tool()
def resolve_virus_name(query: str) -> str:
    """Resolve a virus common/alternative name to its ICTV canonical species name.

    Most dataset columns store ICTV canonical names (e.g. common name
    "Tomato yellow leaf curl virus" ↔ canonical "Begomovirus coheni").
    Call this before filtering species columns with a common name.

    Args:
        query: full or partial name in any language variant used in the
            literature, e.g. "Tomato yellow leaf curl".

    Returns matching rows with Lookup_Key / ICTV_Name / Common_Name /
    Abbreviation; take ICTV_Name from the best hit.
    """
    return _cap(_get('reference/names', {'q': query, 'page_size': 20,
                                         'fields': 'Lookup_Key,ICTV_Name,Common_Name,Abbreviation'}))


# ---------------------------------------------------------------------------
# 工具 7–10：受控智能体（/api/agent/*，与 /api/v1 同主机的站点根）
# ---------------------------------------------------------------------------

@mcp.tool()
def agent_plan(message: str, context: str = "mcp") -> str:
    """Draft a controlled agent plan from a natural-language request (no side effects).

    Calls POST /api/agent/plan on the primer service. The planner is
    deterministic and only drafts; nothing executes until agent_run()
    (or agent_research()) confirms the plan. The message may contain a
    FASTA sequence for primer design / contig classification — the
    sequence itself is never written to the audit log, only key names.

    Args:
        message: natural-language task, e.g. "design primers for
            >s1 ATGGCC..." or "which primers target TSWV?".
        context: short routing hint (default "mcp"); truncated to 64 chars.

    Returns the plan JSON: plan_id, task_type, title, steps, params,
    requires_confirmation, notes, prompt_sha256, created_at.
    """
    return _cap(_post_json('/api/agent/plan',
                           {'message': message, 'context': context}))


@mcp.tool()
def agent_run(plan_id: str, confirm: bool = True) -> str:
    """Execute a previously drafted agent plan; explicit confirmation required.

    Calls POST /api/agent/run with {"plan_id": ..., "confirm": true}.
    Only allow-listed tools are invoked (no user-supplied URLs, SQL or
    shell commands); plans are single-use and expire after ~30 minutes.
    Refuses locally when confirm is not True, before any HTTP request.

    Args:
        plan_id: plan_id returned by agent_plan().
        confirm: must be True. Anything else raises a refusal error.

    Returns the run result JSON (ok, plan_id, task_type, status, result,
    tool, duration_ms, ...).
    """
    if confirm is not True:
        raise RuntimeError('Refused: agent_run requires confirm=True. '
                           'Call agent_plan() first, review the plan, then rerun '
                           'with confirm=True.')
    return _cap(_post_json('/api/agent/run',
                           {'plan_id': plan_id, 'confirm': True}))


@mcp.tool()
def agent_research(topic: str, include_web: bool = True, max_steps: int = 5) -> str:
    """Research a topic end-to-end through the controlled agent: plan, then run.

    Sends message "research: <topic>" to POST /api/agent/plan, then executes
    the returned plan with POST /api/agent/run (confirm=true). Both calls use
    a 120 s timeout. include_web / max_steps are forwarded in the run
    params (the plan endpoint only accepts message/context).

    Args:
        topic: research question or topic, e.g. "potyvirus host range".
        include_web: allow web-backed evidence (default True).
        max_steps: planning budget, clamped 1..20 (default 5).

    Returns {"plan": ..., "run": ...} — when the research planner supports
    it, run carries the answer, citations and trace; when the topic is
    unsupported it returns {"plan": ..., "run": null, "note": ...} and
    executes nothing. Each step is recorded in the audit log
    (event="research_step").
    """
    steps = max(1, min(20, int(max_steps)))
    plan_resp = _post_json('/api/agent/plan', {
        'message': 'research: ' + str(topic).strip(),
        'context': 'mcp',
    }, timeout=120)
    plan = plan_resp.get('plan') if isinstance(plan_resp, dict) else None
    if not isinstance(plan, dict) or not plan.get('plan_id'):
        return _cap({'plan': plan_resp, 'run': None,
                     'note': 'No runnable plan was returned.'})
    if plan.get('requires_confirmation') is not True:
        return _cap({'plan': plan, 'run': None,
                     'note': 'Plan did not require confirmation; no tool was run.'})
    run_resp = _post_json('/api/agent/run', {
        'plan_id': plan['plan_id'],
        'confirm': True,
        'params': {'include_web': bool(include_web), 'max_steps': steps},
    }, timeout=120)
    return _cap({'plan': plan, 'run': run_resp})


@mcp.tool()
def agent_log(limit: int = 20) -> str:
    """Read the redacted agent audit trail (newest entries).

    Calls GET /api/agent/log?limit=<n>. Each entry carries ts, request_id,
    event, task_type, plan_id, prompt_sha256, planner_version, params_keys
    (key names only), tool, status, error, duration_ms and output_summary;
    research runs may add step, state_digest and run_id. FASTA, sequences,
    page text and secrets are never written to ai_log.jsonl.

    Args:
        limit: number of most recent entries, clamped 1..200 (default 20).
            Use this to verify that a plan/run was recorded, or to inspect
            statuses and timings after an agent_research() call.
    """
    n = max(1, min(200, int(limit)))
    return _cap(_site_get('/api/agent/log', {'limit': n}))


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    transport = os.environ.get('PVDB_MCP_TRANSPORT', 'stdio')
    if transport != 'stdio':
        mcp.settings.port = int(os.environ.get('PVDB_MCP_PORT', '5020'))
    mcp.run(transport=transport)
