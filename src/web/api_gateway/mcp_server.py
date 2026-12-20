# -*- coding: utf-8 -*-
"""Plant Virus DB (PVDP) — MCP server (Model Context Protocol).

Wraps the read-only ``/api/v1`` REST API and the controlled ``/api/agent/*``
endpoints for AI assistants (Claude Desktop / ZCode / Cursor).

Surfaces
--------
* 21 tools   — catalog/query/aggregate/record/document/search/name/sequence/
               profile + 4 controlled agent tools + 7 phylodynamics tools.
* 6 resources — catalog (all / per module), dataset metadata, platform stats,
               conventions, per-accession FASTA.
* 3 prompts  — virus brief, evidence check, dataset query recipe.

Transports
----------
stdio (default)::

    python mcp_server.py            # env PVDB_API_URL

streamable-http (optional server-side hosting)::

    PVDB_MCP_TRANSPORT=streamable-http PVDB_MCP_PORT=5020 python mcp_server.py

Design: do not expose 221 REST paths as 221 tools. One catalog, two generic
query tools, five high-frequency lookups, and four controlled agent tools;
tool docstrings are the model-facing manual.
"""
import json
import os
import re
import time
from typing import Optional
from urllib.parse import quote

import requests
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

API_URL = os.environ.get('PVDB_API_URL', 'https://plantvirusdb.top/api/v1').rstrip('/')
TIMEOUT = 60
MAX_CHARS = 60_000          # single tool result cap
CATALOG_MAX_CHARS = 80_000  # full catalog is ~62k compact; keep it parseable
DEFAULT_PAGE = 20
MAX_PAGE = 100              # narrower than REST (1000) to protect context
MAX_BATCH = 20

INSTRUCTIONS = """\
PVDP (Plant Virus Database Platform) exposes plant-virus sequences, ICTV
taxonomy, hosts/vectors, primers, symptoms, compounds, structures and
literature through a read-only REST API.

Workflow:
1. api_catalog() first — never guess a dataset id; ids are "module.name".
2. resolve_virus_name() before filtering species columns (they store ICTV
   canonical names; common names are not valid filters).
3. virus_profile(name) for a one-call cross-module profile; dataset_query()
   for tables; get_record() for one full row; get_sequence() for residues.
4. Cite the dataset id/endpoint, count and retrieval date for every number.

Safety: query tools are read-only. agent_plan/agent_run/agent_research execute
allow-listed jobs with side effects — always show the plan to the user and get
confirmation before agent_run. agent_run refuses unless confirm=True.

Limits: page_size <= 100, one result <= 60k characters (the full catalog is
returned up to 80k so it stays valid JSON), 120 requests/min/IP.
For caveats and claim calibration, follow the plant-virus-evidence skill.
Companion skills: plant-virus-db (retrieval), plant-virus-evidence (appraisal),
plant-virus-workflow (multi-step briefs/comparisons), plant-virus-phylo-analysis
(phylodynamics workflow).

Phylodynamics (Evolution Analysis jobs, /tools/evolution/):
- evolution_temporal_signal(job_id) -> EvoTempo Mantel + root-to-tip regression
  for an existing evolution job (requires TreeTime dating done).
- evolution_tdrp(job_id) -> DeepPoW Mode A TDRP diagnostics on the same job.
- BEAST-based upload tools: deeppow_mode_b (rate .log + posterior .trees + HKY
  .log), evotempo_drt_xml (BEAST XML -> randomized-date XMLs), evotempo_bets
  (path-sampling/stepping-stone logs). BEAST itself is not installed on the
  server; DRT replicates must be run externally. Always disclose that Mode A
  rates on a TreeTime job are derived from TreeTime branch lengths and that
  BEAST relaxed-clock trees are preferred for definitive TDRP inference.
"""

mcp = FastMCP('plant-virus-db', instructions=INSTRUCTIONS)

_READ = ToolAnnotations(readOnlyHint=True, idempotentHint=True, openWorldHint=False)
_AGENT_PLAN = ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                              idempotentHint=False, openWorldHint=False)
_AGENT_RUN = ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                             idempotentHint=False, openWorldHint=False)
_AGENT_RESEARCH = ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                  idempotentHint=False, openWorldHint=True)
_PHYLO_RUN = ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                           idempotentHint=False, openWorldHint=False)


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------

def _get(path, params=None):
    """GET API_URL/path; non-200 raises RuntimeError (surfaced to the model)."""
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
    try:
        return r.json()
    except ValueError:
        raise RuntimeError('Non-JSON response from %s.' % url)


def _get_text(path, params=None):
    """GET a text response (FASTA); same error handling as _get."""
    url = '%s/%s' % (API_URL, path.lstrip('/'))
    try:
        r = requests.get(url, params=params or {}, timeout=TIMEOUT,
                         headers={'Accept': 'text/x-fasta, text/plain'})
    except requests.RequestException as e:
        raise RuntimeError('API unreachable at %s (%s).' % (url, e))
    if r.status_code == 429:
        raise RuntimeError('429 rate limited (120 req/min per IP). Wait and retry.')
    if r.status_code != 200:
        raise RuntimeError('HTTP %s from %s: %s' % (r.status_code, url, r.text[:300]))
    return r.text


def _session():
    return requests


# ---------------------------------------------------------------------------
# Site root / controlled agent endpoints (/api/agent/*)
# ---------------------------------------------------------------------------

def _site_base():
    """Site root: strip trailing /api/v1 or /api from PVDB_API_URL."""
    base = API_URL.rstrip('/')
    for suffix in ('/api/v1', '/api'):
        if base.endswith(suffix):
            return base[:-len(suffix)].rstrip('/')
    return base


def _http_error(response, url):
    """Readable RuntimeError; never echoes request payloads (may hold FASTA)."""
    detail = ''
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict):
        detail = body.get('error') or body.get('message') or body.get('code') or ''
        if isinstance(detail, dict):
            detail = detail.get('message') or detail.get('status') or ''
    detail = ' '.join(str(detail).split())[:300]
    return RuntimeError('HTTP %s from %s: %s'
                        % (response.status_code, url,
                           detail or response.reason or 'request failed'))


def _site_get(path, params=None, timeout=TIMEOUT):
    url = '%s/%s' % (_site_base(), path.lstrip('/'))
    try:
        r = _session().get(url, params=params or {}, timeout=timeout or TIMEOUT,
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
    url = '%s/%s' % (_site_base(), path.lstrip('/'))
    try:
        r = _session().post(url, json=payload, timeout=timeout or TIMEOUT,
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


_TRUNC_NOTE = ('response exceeded the {limit}-char tool cap; narrow the query '
               'with filters/page_size/fields, or use the REST endpoint for '
               'the complete document')


def _trunc_envelope(payload, text, limit):
    """Small valid-JSON envelope for a structured payload that cannot be trimmed."""
    env = {'truncated': True, 'original_chars': len(text), 'limit': limit,
           'note': _TRUNC_NOTE.format(limit=limit)}
    if isinstance(payload, dict):
        env['keys'] = sorted(str(k) for k in payload)
    env['preview'] = text[:max(0, limit - 600)]
    return json.dumps(env, ensure_ascii=False, separators=(',', ':'))


def _cap(payload, limit=MAX_CHARS):
    """Serialize a tool result, never returning invalid JSON for structures.

    Strings (FASTA) are cut with a visible marker. Dicts carrying a row list
    (data/entries/items/rows) are trimmed row-by-row and annotated; any other
    oversized structure becomes a small valid-JSON envelope with its keys,
    sizes and a preview. Before 2026-12-08 a hard cut could turn large
    responses into unparseable JSON (catalog, phylo/taxonomy, search 100).
    """
    if isinstance(payload, str):
        text = payload
        if len(text) > limit:
            text = text[:limit] + ' …[truncated %d chars; narrow the query]' % (
                len(text) - limit)
        return text

    text = json.dumps(payload, ensure_ascii=False, default=str,
                      separators=(',', ':'))
    if len(text) <= limit:
        return text

    if isinstance(payload, dict):
        for key in ('data', 'entries', 'items', 'rows'):
            rows = payload.get(key)
            if not isinstance(rows, list):
                continue
            rows = list(rows)
            trimmed = dict(payload)
            while rows:
                rows.pop()
                trimmed[key] = rows
                meta = trimmed.get('meta')
                if isinstance(meta, dict):
                    meta = dict(meta)
                    meta['truncated'] = True
                    meta['returned'] = len(rows)
                    meta['note'] = _TRUNC_NOTE.format(limit=limit)
                    trimmed['meta'] = meta
                else:
                    trimmed['truncated'] = True
                    trimmed['returned'] = len(rows)
                    trimmed['note'] = _TRUNC_NOTE.format(limit=limit)
                candidate = json.dumps(trimmed, ensure_ascii=False, default=str,
                                       separators=(',', ':'))
                if len(candidate) <= limit:
                    return candidate
            break
    elif isinstance(payload, list):
        rows = list(payload)
        while rows:
            rows.pop()
            env = {'truncated': True, 'returned': len(rows),
                   'note': _TRUNC_NOTE.format(limit=limit), 'data': rows}
            candidate = json.dumps(env, ensure_ascii=False, default=str,
                                   separators=(',', ':'))
            if len(candidate) <= limit:
                return candidate
    return _trunc_envelope(payload, text, limit)


_CATALOG = {'ts': 0.0, 'data': None}


def _catalog(ttl=60):
    """Cached GET /api/v1 (the catalog is stable for a minute at a time)."""
    import time
    now = time.time()
    if _CATALOG['data'] is None or now - _CATALOG['ts'] > ttl:
        _CATALOG['data'] = _get('')
        _CATALOG['ts'] = now
    return _CATALOG['data']


# ---------------------------------------------------------------------------
# Tools 1–7: discovery and read-only retrieval
# ---------------------------------------------------------------------------

@mcp.tool(annotations=_READ)
def api_catalog(module: str = None) -> str:
    """List every queryable dataset and document endpoint of the Plant Virus DB API.

    ALWAYS call this first to discover valid dataset ids (format "module.name",
    e.g. "reference.sequences", "primers.catalog", "associations.pairs").

    Args:
        module: optional filter to one module name (reference, taxonomy, hosts,
            primers, gallery, symptoms, compounds, stats, geo, eve, genes,
            associations, network, vectors, pamir, literature, phylo,
            structures, proteomes, chem, diseases, control, mirna, ...).
            Omit for all modules.

    Returns per-dataset: endpoint, row count, columns, filterable columns,
    searchable columns and primary key.
    """
    cat = _catalog()
    if module:
        modules = cat.get('modules', {})
        if module not in modules:
            raise RuntimeError('unknown module %r. Valid: %s'
                               % (module, ', '.join(sorted(modules))))
        cat = {**cat, 'modules': {module: modules[module]}}
    return _cap(cat, CATALOG_MAX_CHARS)


@mcp.tool(annotations=_READ)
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
            "true"/"false" works for flag columns. Unknown columns are ignored
            and reported in meta.notes (check it before trusting a count).
        q: fuzzy substring search over the dataset's search columns.
        page: 1-based page number.
        page_size: rows per page (default 20, max 100 in MCP).
        sort: column name; order: "asc" (default) or "desc".
        fields: comma-separated columns to return, e.g. "Accession,Species_NCBI".

    Returns {"meta": {total, page, page_size, pages, notes}, "data": [...]}.
    Species columns hold ICTV canonical names — resolve common names with
    resolve_virus_name() first, or just use q=.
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
        params[k] = v          # list -> repeated params -> API OR semantics
    module, _, name = dataset.partition('.')
    if not name:
        raise RuntimeError('dataset must be "module.name", e.g. "reference.sequences". '
                           'Call api_catalog() for the full list.')
    return _cap(_get('%s/%s' % (module, name), params))


@mcp.tool(annotations=_READ)
def aggregate_dataset(dataset: str, group_by: str, filters: dict = None, q: str = None,
                      limit: int = 50) -> str:
    """Count rows grouped by 1-3 columns of a dataset (with optional filters/search).

    Backed by GET /api/v1/<module>/<name>/aggregate. Returns
    {"meta": {"group_by": [...], "total_groups": N, "returned": K, "notes": []},
     "data": [{<group columns>, "count": n}, ...]} sorted by count descending.
    Use this instead of paging through rows to answer "how many per X" questions.

    Args:
        dataset: dataset id from api_catalog(), e.g. "reference.refseqs".
        group_by: one column name or 1-3 comma-separated columns, e.g.
            "VMR_Family" or "Family,Genus".
        filters: exact-match filters keyed by canonical column name
            (list value = OR), same semantics as dataset_query().
        q: fuzzy substring search over the dataset search columns before grouping.
        limit: maximum groups returned (default 50, clamped 1..200).
    """
    module, _, name = dataset.partition('.')
    if not name:
        raise RuntimeError('dataset must be "module.name", e.g. "reference.refseqs". '
                           'Call api_catalog() for the full list.')
    dims = [d.strip() for d in str(group_by or '').split(',') if d.strip()]
    if not 1 <= len(dims) <= 3:
        raise RuntimeError('group_by needs 1-3 comma-separated column names')
    for d in dims:
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,63}', d):
            raise RuntimeError('invalid group_by column name: %r' % d)
    try:
        n = max(1, min(200, int(limit)))
    except (TypeError, ValueError):
        raise RuntimeError('limit must be an integer 1..200')
    params = {'group_by': ','.join(dims), 'limit': n}
    if q:
        params['q'] = q
    for k, v in (filters or {}).items():
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,63}', str(k)):
            raise RuntimeError('invalid filter column: %r' % k)
        params[k] = v
    return _cap(_get('%s/%s/aggregate' % (module, name), params))


@mcp.tool(annotations=_READ)
def get_record(dataset: str, key: str) -> str:
    """Fetch one full record by its primary key.

    Args:
        dataset: dataset id with a pk, e.g. "reference.refseqs".
        key: pk value — accessions include the version, e.g. "MW365399.1".

    Example: get_record("reference.refseqs", "MW080369.1")
    """
    module, _, name = dataset.partition('.')
    if not name:
        raise RuntimeError('dataset must be "module.name". Call api_catalog() first.')
    return _cap(_get('%s/%s/%s' % (module, name, quote(str(key), safe=''))))


@mcp.tool(annotations=_READ)
def fetch_document(path: str, pretty: bool = False) -> str:
    """Fetch a raw JSON document or custom endpoint — anything under /api/v1/ that is
    NOT a paginated dataset.

    Typical paths:
      "stats/platform"            15 platform headline stats
      "stats/dashboard"           reference-DB KPIs & distributions
      "eve/landscape"             EVE overview (150k loci)
      "eve/phylo"                 EVE RT phylogeny + Newick
      "phylo/molecular/Potyviridae"   molecular trees of one family
      "network/graph"             full virus-vector-host network
      "compounds"                 antiviral compound list (1,670)
      "compounds/(-)-epicatechin 3-gallate"   one compound with full evidence
      "pamir/genomes/NC_116488"   one viral genome with gene annotation
      "structures/rvpsd/species/<name>"   species + protein models
      "virus360/<name>"           cross-module profile (prefer virus_profile())
      "openapi.json"              machine-readable API spec
      "openapi.yaml"              the same spec as YAML

    Oversized documents (e.g. "phylo/taxonomy" ~296k, "literature/years/2024"
    ~1.8M) exceed the 60k result cap. Rows are trimmed when the payload has a
    data/entries list; otherwise a valid-JSON envelope with truncated=true,
    keys and a preview is returned. Use the REST endpoint directly when the
    complete document is required.

    Paginated tables should use dataset_query() instead.
    """
    return _cap(_get(path, {'pretty': '1'} if pretty else None))


@mcp.tool(annotations=_READ)
def global_search(q: str, record_type: str = None, limit: int = 20) -> str:
    """Global cross-module keyword search over ~48k curated index records.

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


@mcp.tool(annotations=_READ)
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


@mcp.tool(annotations=_READ)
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
# Tools 8–9: high-frequency composite lookups
# ---------------------------------------------------------------------------

@mcp.tool(annotations=_READ)
def virus_profile(name: str) -> str:
    """Cross-module profile for one virus: taxonomy, hosts, vectors, primers,
    symptoms, photos, structures, compounds, literature and knowledge sources.

    This is the best single call for "tell me about virus X" / "what do you have
    on X". It resolves common names, acronyms and isolate forms, and returns
    `coverage` + `provenance` (snapshot time, match rule, dataset paths) so the
    answer can cite the evidence trail.

    Args:
        name: virus name in any form, e.g. "TYLCV",
            "Tomato yellow leaf curl virus", "Begomovirus coheni".

    Read it with the plant-virus-evidence skill: `papers` counts are mentions,
    `related_species` and satellites are excluded from species totals, and a
    section with an `error` is not zero evidence.
    """
    name = str(name or '').strip()
    if not name:
        raise RuntimeError('name is required, e.g. virus_profile("TYLCV")')
    return _cap(_get('virus360/' + quote(name, safe='')))


@mcp.tool(annotations=_READ)
def get_sequence(accessions: str, format: str = 'fasta', source: str = 'auto') -> str:
    """Fetch residues for one or more accessions (max 20).

    The dataset endpoints return sequence *metadata*; this returns the actual
    FASTA/JSON residues from the ref (non-redundant) or full GenBank snapshot.

    Args:
        accessions: comma-separated accessions, versioned or versionless,
            e.g. "MW365399.1" or "MW365399,MW080369.1".
        format: "fasta" (default) or "json".
        source: "auto" (ref then full, default), "ref", or "full".

    Returns FASTA text, or the JSON envelope with accession/header/length/
    sequence/source per record. Missing accessions are reported, not invented.
    """
    fmt = (format or 'fasta').lower()
    source = (source or 'auto').lower()
    if fmt not in ('fasta', 'json'):
        raise RuntimeError('fmt must be fasta or json')
    if source not in ('auto', 'ref', 'full'):
        raise RuntimeError('source must be auto, ref or full')
    accs = [a.strip() for a in str(accessions or '').replace('\n', ',').split(',') if a.strip()]
    if not accs:
        raise RuntimeError('accessions is required, e.g. "MW365399.1"')
    if len(accs) > MAX_BATCH:
        raise RuntimeError('at most %d accessions per call' % MAX_BATCH)
    params = {'accessions': ','.join(accs), 'source': source}
    if fmt == 'fasta':
        return _cap(_get_text('reference/sequence', {**params, 'format': 'fasta'}))
    return _cap(_get('reference/sequence', {**params, 'format': 'json'}))


# ---------------------------------------------------------------------------
# Tools 10–13: controlled agent (/api/agent/*)
# ---------------------------------------------------------------------------

@mcp.tool(annotations=_AGENT_PLAN)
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


@mcp.tool(annotations=_AGENT_RUN)
def agent_run(plan_id: str, confirm: bool = True) -> str:
    """Execute a previously drafted agent plan; explicit confirmation required.

    Calls POST /api/agent/run with {"plan_id": ..., "confirm": true}.
    Only allow-listed tools are invoked (no user-supplied URLs, SQL or
    shell commands); plans are single-use and expire after ~30 minutes.
    Refuses locally when confirm is not True, before any HTTP request.

    Show the plan to the user and obtain confirmation before calling this.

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


@mcp.tool(annotations=_AGENT_RESEARCH)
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


@mcp.tool(annotations=_READ)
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
# Phylodynamics tools (Evolution Analysis job service, /tools/evolution/api)
# ---------------------------------------------------------------------------

_VGV_JOB_RE = re.compile(r'^vgv_[0-9]{8}_[0-9]{6}_([0-9a-f]{32}|[0-9a-f]{8})$')
_PHYLO_JOB_RE = re.compile(r'^phylo_[0-9]{8}_[0-9]{6}_([0-9a-f]{32}|[0-9a-f]{8})$')


def _phylo_request(method, path, payload=None, params=None, timeout=TIMEOUT):
    """Call /tools/evolution/api/<path> on the site root."""
    url = '%s/tools/evolution/api/%s' % (_site_base(), path.lstrip('/'))
    try:
        if method == 'GET':
            r = _session().get(url, params=params or {}, timeout=timeout or TIMEOUT,
                               headers={'Accept': 'application/json'})
        else:
            r = _session().post(url, json=payload or {}, timeout=timeout or TIMEOUT,
                                headers={'Accept': 'application/json',
                                         'Content-Type': 'application/json'})
    except requests.RequestException as e:
        raise RuntimeError('Evolution API unreachable at %s (%s)' % (url, e))
    if r.status_code == 404:
        raise RuntimeError('404 not found: %s. Check the job id or call phylo_catalog().' % url)
    if r.status_code == 429:
        raise RuntimeError('429 rate limited (120 req/min per IP). Wait a few seconds and retry.')
    if r.status_code not in (200, 202):
        raise _http_error(r, url)
    try:
        return r.json()
    except ValueError:
        raise RuntimeError('Non-JSON response from %s.' % url)


def _phylo_site_url(path):
    return _site_base() + path if str(path).startswith('/') else _site_base() + '/' + str(path)


def _temporal_doc(job_id, run=True, wait=True, timeout=240):
    jid = str(job_id or '').strip()
    if not _VGV_JOB_RE.match(jid):
        raise RuntimeError('job_id must look like vgv_YYYYMMDD_HHMMSS_xxxxxxxx '
                           '(from /tools/evolution/ jobs).')
    doc = _phylo_request('GET', 'jobs/%s/temporal' % jid, timeout=30)
    if doc.get('ok') or not run:
        return jid, doc
    if doc.get('status') != 'running':
        _phylo_request('POST', 'jobs/%s/temporal' % jid, {}, timeout=30)
    if not wait:
        return jid, _phylo_request('GET', 'jobs/%s/temporal' % jid, timeout=30)
    deadline = time.time() + max(5, min(int(timeout), 600))
    while time.time() < deadline:
        time.sleep(2)
        st = _phylo_request('GET', 'jobs/%s' % jid, timeout=30)
        ts = (st.get('stages') or {}).get('temporal')
        if ts == 'done':
            out = _phylo_request('GET', 'jobs/%s/temporal' % jid, timeout=30)
            if out.get('ok'):
                return jid, out
            raise RuntimeError('temporal analysis finished without a result')
        if ts == 'error':
            raise RuntimeError('temporal analysis failed: %s'
                               % (st.get('message') or 'unknown error'))
    raise RuntimeError('timed out waiting for temporal analysis on %s; retry '
                       'evolution_temporal_signal(job_id="%s", run=False, wait=False) later'
                       % (jid, jid))


def _temporal_downloads(jid):
    base = '%s/tools/evolution/api/jobs/%s/temporal' % (_site_base(), jid)
    return {'json': base, 'csv': base + '?format=csv', 'pdf': base + '?format=pdf'}


@mcp.tool(annotations=_READ)
def phylo_catalog() -> str:
    """List phylodynamics tools, endpoints, limits and citations.

    Covers EvoTempo Mantel/RTT/DRT/BETS, DeepPoW Mode A/B and the BEAST upload
    tools exposed under /tools/evolution/api/phylo/. Call this first before
    invoking a phylo tool so limits and input expectations are clear.
    """
    return _cap(_phylo_request('GET', 'phylo/catalog', timeout=30))


@mcp.tool(annotations=_PHYLO_RUN)
def evolution_temporal_signal(job_id: str, run: bool = True, wait: bool = True,
                              timeout: int = 240) -> str:
    """Run EvoTempo Mantel test + root-to-tip regression on an evolution job.

    Takes a completed Evolution Analysis job id (vgv_YYYYMMDD_HHMMSS_xxxxxxxx)
    that already has TreeTime dating outputs. If no temporal result exists it
    submits the server-side R stage (reads aligned.fa + dates.tsv, builds TN93
    distances + NJ tree, runs EvoTempo Mantel with permutation and RTT with
    root re-optimisation + permutation). Returns mantel/rtt summaries plus
    download URLs (JSON/CSV/PDF). Read-only if a result already exists.

    Args:
        job_id: Evolution job id.
        run: submit/run the analysis if no result exists yet (default True).
        wait: poll until the stage finishes (default True).
        timeout: max seconds to wait (clamped 5..600).
    """
    jid, doc = _temporal_doc(job_id, run=run, wait=wait, timeout=timeout)
    if not doc.get('ok'):
        return _cap({'ok': False, 'job_id': jid, 'status': doc.get('status'),
                     'note': 'No temporal result yet. Call again with run=True '
                             'after TreeTime dating is done for this job.'})
    out = {
        'ok': True, 'job_id': jid, 'generated': doc.get('generated'),
        'n_tips': doc.get('n_tips'),
        'mantel': {k: v for k, v in (doc.get('mantel') or {}).items() if k != 'points'},
        'rtt': {k: v for k, v in (doc.get('rtt') or {}).items() if k != 'points'},
        'notes': doc.get('notes'),
        'downloads': _temporal_downloads(jid),
    }
    return _cap(out)


@mcp.tool(annotations=_PHYLO_RUN)
def evolution_tdrp(job_id: str, run: bool = True, wait: bool = True,
                   timeout: int = 240) -> str:
    """Run DeepPoW Mode A TDRP diagnostics on an evolution job.

    Uses the job's TreeTime time tree + divergence tree (branch_rates.tsv when
    present, otherwise divergence_length / time_length per branch) to fit the
    PoW rate-decay model: mu_0, mu_infty, k, Delta AIC/BIC, 5% trimmed
    robustness and the DeepPoW traffic-light status. For definitive TDRP
    inference prefer BEAST relaxed-clock rates; TreeTime-derived rates are an
    approximation and a strict-clock TreeTime job usually gives a flat signal.

    Args:
        job_id: Evolution job id (TreeTime dating must be done).
        run: submit/run the analysis if no result exists yet (default True).
        wait: poll until the stage finishes (default True).
        timeout: max seconds to wait (clamped 5..600).
    """
    jid, doc = _temporal_doc(job_id, run=run, wait=wait, timeout=timeout)
    if not doc.get('ok'):
        return _cap({'ok': False, 'job_id': jid, 'status': doc.get('status'),
                     'note': 'No TDRP result yet. Call again with run=True '
                             'after TreeTime dating is done for this job.'})
    dp = {k: v for k, v in (doc.get('deeppow') or {}).items()
          if k not in ('points', 'curve')}
    return _cap({'ok': True, 'job_id': jid, 'generated': doc.get('generated'),
                 'n_tips': doc.get('n_tips'), 'deeppow': dp,
                 'caveat': 'Mode A rates on a TreeTime job are derived from '
                           'TreeTime branch lengths; BEAST relaxed-clock tree '
                           'rates are preferred for definitive TDRP inference.',
                 'downloads': _temporal_downloads(jid)})


@mcp.tool(annotations=_PHYLO_RUN)
def deeppow_mode_b(rate_log: str, trees: str, hky_log: str = '',
                   sub_model: str = 'HKY', virus_type: str = 'RNA',
                   sample_size: int = 50, seed: int = 42, wait: bool = True,
                   timeout: int = 300) -> str:
    """Run DeepPoW Mode B posterior-ensemble PoW calibration (BEAST inputs).

    Requires BEAST posterior outputs as file text:
      - rate_log: short-term substitution-rate log (.log) with meanRate column
      - trees: posterior trees file (.trees) with tree lines
      - hky_log: standard HKY log (.log) with kappa + 4 frequencies (required
        when sub_model='HKY'; omit for 'JC69')
    Starts an async server job and polls it when wait=True. Returns calibrated
    tree download URLs (NEXUS/Newick). sample_size is clamped 10..200.

    Args:
        rate_log: text content of the BEAST rate log.
        trees: text content of the posterior trees file.
        hky_log: text content of the HKY log (HKY85 only).
        sub_model: 'HKY' (default) or 'JC69'.
        virus_type: 'RNA' (muMax 3.65e-2), 'ssDNA' (2.0e-2) or 'dsDNA' (3.0e-3).
        sample_size: trees to sample, 10..200 (default 50).
        seed: RNG seed (default 42).
        wait: poll until done (default True).
        timeout: wait timeout in seconds (clamped 5..600).
    """
    if not str(rate_log or '').strip():
        raise RuntimeError('rate_log is required (text of the BEAST meanRate log).')
    if not str(trees or '').strip():
        raise RuntimeError('trees is required (text of the BEAST posterior .trees file).')
    if len(rate_log.encode('utf-8')) > 12 * 1024 * 1024:
        raise RuntimeError('rate_log exceeds the 12 MB API limit; trim burn-in or use the web UI.')
    if len(trees.encode('utf-8')) > 35 * 1024 * 1024:
        raise RuntimeError('trees exceeds the 35 MB API limit; sample fewer trees or use the web UI.')
    if str(sub_model).upper() == 'HKY' and not str(hky_log or '').strip():
        raise RuntimeError("hky_log is required when sub_model='HKY' (use sub_model='JC69' without it).")
    payload = {
        'rate_log': rate_log, 'trees': trees, 'sub_model': str(sub_model).upper(),
        'virus_type': str(virus_type or 'RNA'), 'sample_size': int(sample_size),
        'seed': int(seed),
    }
    if hky_log:
        payload['hky_log'] = hky_log
    resp = _phylo_request('POST', 'phylo/deeppow/mode-b', payload, timeout=60)
    jid = resp.get('job_id')
    if not jid:
        raise RuntimeError('Mode B submission returned no job_id: %s' % resp)
    if not wait:
        return _cap({'ok': True, 'job_id': jid, 'status': 'running',
                     'status_path': _phylo_site_url('/tools/evolution/api/phylo/jobs/%s' % jid),
                     'note': 'Poll phylo_job_status(job_id="%s").' % jid})
    deadline = time.time() + max(5, min(int(timeout), 600))
    while time.time() < deadline:
        time.sleep(2)
        st = _phylo_request('GET', 'phylo/jobs/%s' % jid, timeout=30)
        status = st.get('status')
        if status == 'done':
            res = st.get('result') or {}
            dl = {k: _phylo_site_url('/tools/evolution/api' + v)
                  for k, v in (res.get('downloads') or {}).items()}
            out = {k: v for k, v in res.items() if k not in ('downloads', 'download_paths')}
            out['downloads'] = dl
            return _cap({'ok': True, 'job_id': jid, 'status': 'done', 'result': out})
        if status == 'error':
            raise RuntimeError('Mode B failed: %s' % (st.get('error') or 'unknown error'))
    raise RuntimeError('timed out waiting for Mode B job %s; poll phylo_job_status(job_id="%s")'
                       % (jid, jid))


@mcp.tool(annotations=_PHYLO_RUN)
def evotempo_drt_xml(xml: str, nreps: int = 20, clusters_csv: str = '',
                     cluster_method: str = 'murray', prefix: str = 'DRT') -> str:
    """Generate EvoTempo date-randomization (DRT) BEAST XML replicates.

    Takes the text of a BEAST 1.x or 2.x XML template; shuffles sampling dates
    (optionally within clusters from clusters_csv with taxon + cluster columns)
    and returns a zip download of randomized XML files. BEAST is not installed
    on the server, so replicates must be run externally in BEAST.

    Args:
        xml: text content of the BEAST XML template.
        nreps: number of randomized replicates, 1..100 (default 20).
        clusters_csv: optional CSV text with taxon and cluster columns.
        cluster_method: 'murray' (default) or 'tipdatingbeast'.
        prefix: output filename prefix (default 'DRT').
    """
    if not str(xml or '').strip():
        raise RuntimeError('xml is required (text of the BEAST XML template).')
    if len(xml.encode('utf-8')) > 5 * 1024 * 1024:
        raise RuntimeError('xml exceeds the 5 MB API limit.')
    payload = {'xml': xml, 'nreps': int(nreps), 'cluster_method': str(cluster_method),
               'prefix': str(prefix or 'DRT')}
    if clusters_csv:
        payload['clusters_csv'] = clusters_csv
    res = _phylo_request('POST', 'phylo/drt', payload, timeout=200)
    if res.get('download_path'):
        res['download_url'] = _phylo_site_url('/tools/evolution/api' + res['download_path'])
    return _cap(res)


@mcp.tool(annotations=_PHYLO_RUN)
def evotempo_bets(het_log: str = '', iso_log: str = '',
                  het_mle: Optional[float] = None,
                  iso_mle: Optional[float] = None) -> str:
    """EvoTempo BETS: compare heterochronous vs isochronous marginal likelihoods.

    Supply BEAST Path Sampling / Stepping Stone output log text (the last line
    containing "marginal likelihood" / "marginal L" is parsed) or pass numeric
    log marginal likelihoods directly. Returns log(BF) = logML_het - logML_iso
    and its Kass & Raftery (1995) evidence category.

    Args:
        het_log: text of the heterochronous model output log.
        iso_log: text of the isochronous model output log.
        het_mle: optional numeric log marginal likelihood for the het model.
        iso_mle: optional numeric log marginal likelihood for the iso model.
    """
    payload = {}
    if het_log:
        payload['het_log'] = het_log
    if iso_log:
        payload['iso_log'] = iso_log
    if het_mle is not None:
        payload['het_mle'] = float(het_mle)
    if iso_mle is not None:
        payload['iso_mle'] = float(iso_mle)
    if not payload:
        raise RuntimeError('provide het_log/iso_log text or het_mle/iso_mle numbers.')
    return _cap(_phylo_request('POST', 'phylo/bets', payload, timeout=30))


@mcp.tool(annotations=_READ)
def phylo_job_status(job_id: str) -> str:
    """Check an async phylodynamics upload job (currently DeepPoW Mode B).

    Args:
        job_id: id returned by deeppow_mode_b (phylo_YYYYMMDD_HHMMSS_xxxxxxxx).
    """
    jid = str(job_id or '').strip()
    if not _PHYLO_JOB_RE.match(jid):
        raise RuntimeError('job_id must look like phylo_YYYYMMDD_HHMMSS_xxxxxxxx')
    st = _phylo_request('GET', 'phylo/jobs/%s' % jid, timeout=30)
    res = st.get('result')
    if isinstance(res, dict) and res.get('downloads'):
        res = dict(res)
        res['downloads'] = {k: _phylo_site_url('/tools/evolution/api' + v)
                            for k, v in res['downloads'].items()}
        st = dict(st)
        st['result'] = res
    return _cap(st)


# ---------------------------------------------------------------------------
# Resources: read-only context that clients can attach without a tool call
# ---------------------------------------------------------------------------

@mcp.resource('pvdb://catalog', name='Dataset catalog',
              description='Every module, dataset, endpoint, column, filter and primary key.',
              mime_type='application/json')
def resource_catalog() -> str:
    return _cap(_catalog(), CATALOG_MAX_CHARS)


@mcp.resource('pvdb://catalog/{module}', name='Module catalog',
              description='Datasets of one module (reference, taxonomy, hosts, ...).',
              mime_type='application/json')
def resource_module(module: str) -> str:
    modules = _catalog().get('modules', {})
    if module not in modules:
        raise RuntimeError('unknown module %r. Valid: %s'
                           % (module, ', '.join(sorted(modules))))
    return _cap({module: modules[module]}, CATALOG_MAX_CHARS)


@mcp.resource('pvdb://dataset/{dataset}', name='Dataset metadata',
              description='Columns, filters, search columns and primary key of one dataset.',
              mime_type='application/json')
def resource_dataset(dataset: str) -> str:
    module, _, name = str(dataset).partition('.')
    suffix = '/%s/%s' % (module, name)
    for blk in _catalog().get('modules', {}).values():
        for item in blk.get('datasets', []):
            if str(item.get('endpoint', '')).rstrip('/').endswith(suffix):
                return _cap(item)
    raise RuntimeError('unknown dataset %r. Valid ids look like "reference.sequences"; '
                       'read pvdb://catalog.' % dataset)


@mcp.resource('pvdb://stats/platform', name='Platform statistics',
              description='Headline counts used in citations (records, species, structures, ...).',
              mime_type='application/json')
def resource_stats() -> str:
    return _cap(_get('stats/platform'))


@mcp.resource('pvdb://conventions', name='API conventions',
              description='Pagination, filtering, search, sorting, CORS and rate-limit rules.',
              mime_type='application/json')
def resource_conventions() -> str:
    return _cap(_catalog().get('conventions', {}))


@mcp.resource('pvdb://sequence/{accession}', name='Sequence (FASTA)',
              description='Residues for one accession from the ref or full GenBank snapshot.',
              mime_type='text/x-fasta')
def resource_sequence(accession: str) -> str:
    return _cap(_get_text('reference/sequence/' + quote(str(accession), safe=''),
                          {'format': 'fasta'}))


# ---------------------------------------------------------------------------
# Prompts: reusable instructions the client can render
# ---------------------------------------------------------------------------

@mcp.prompt(name='virus_brief',
            description='Build a cited PVDP brief for one virus.')
def prompt_virus_brief(name: str) -> str:
    return f"""\
Produce an evidence-cited brief for the plant virus: {name}

Steps:
1. virus_profile("{name}") — read taxonomy, hosts, vectors, primers, symptoms,
   structures, compounds, papers, coverage and provenance.
2. resolve_virus_name("{name}") if the profile resolved a common name; quote
   the ICTV canonical species once.
3. Only drill into datasets that the profile shows as non-empty
   (dataset_query / get_record / get_sequence).
4. Follow the plant-virus-evidence skill: papers are mentions, related species
   and satellites are excluded from totals, predicted structures are not
   experimental, empty sections mean "no record in this snapshot".

Output: 4-8 bullet findings, each with dataset id/endpoint, count and retrieval
date; then caveats; then optional next queries. Never invent accessions,
counts, hosts or citations."""


@mcp.prompt(name='evidence_check',
            description='Check a claim against PVDP evidence and calibrate the wording.')
def prompt_evidence_check(claim: str, virus: str = '') -> str:
    target = (' about ' + virus) if virus else ''
    return f"""\
Verify this claim{target} against PVDP, then rewrite it only as strongly as the
evidence allows:

Claim: {claim}

1. Search: global_search() and/or virus_profile({virus or '<virus>'}).
2. Open the specific datasets behind each part (taxonomy, hosts, vectors,
   primers, structures, compounds, literature).
3. Classify each part as curated (taxonomy/refseqs), curated association
   (PAMiRDB), GenBank record, literature mention, or prediction.
4. Keep / soften / reject each part; state what would change the verdict.

Return a table: claim part | verdict | evidence (dataset, count, date) | caveat.
An empty result is "no record in this snapshot", not proof of absence."""


@mcp.prompt(name='dataset_recipe',
            description='Explain how to query one dataset correctly.')
def prompt_dataset_recipe(dataset: str) -> str:
    return f"""\
Explain how to query the PVDP dataset "{dataset}" and give one working call.

1. api_catalog() — locate the dataset; list its `filter`, `search`, `pk` and
   column names.
2. Point out the ICTV canonical-name rule for species columns.
3. Give a dataset_query() example using only advertised filter columns; if a
   filter is not in the catalog, say so instead of guessing.
4. Give the REST equivalent: GET /api/v1/<module>/<name>?<filters>&page_size=...
5. Note pagination (page_size <= 100 in MCP), meta.total and meta.notes."""


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    transport = os.environ.get('PVDB_MCP_TRANSPORT', 'stdio')
    if transport != 'stdio':
        mcp.settings.port = int(os.environ.get('PVDB_MCP_PORT', '5020'))
    mcp.run(transport=transport)
