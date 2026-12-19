# -*- coding: utf-8 -*-
"""Comprehensive test matrix for all PVDP MCP tools, resources and prompts.

Runs the real MCP server over stdio (the same way Claude Desktop / ZCode /
Cursor launch it), calls every tool with the example data in
``mcp_tool_examples.py`` and validates the response semantics.

Usage::

    python mcp_tools_test.py                        # live API
    python mcp_tools_test.py --api http://127.0.0.1:5011/api/v1
    python mcp_tools_test.py --only virus_profile,get_sequence
    python mcp_tools_test.py --delay 0.5            # gentler on the 120 req/min limit

Exit code 0 only when every case passes. Writes a JSON + Markdown report under
``test_reports/`` next to this file.

Assertion vocabulary (see ``mcp_tool_examples.py``):
  json            response must parse as JSON
  keys            top-level keys that must exist
  contains        substrings that must appear in the raw text
  not_contains    substrings that must NOT appear
  min_len/max_len raw text length bounds
  eq/gte/lte      dotted-path value equality / numeric bounds
  error           expected failure; substring must appear in the error text
  check           named semantic validator (rows, record, fasta, profile, ...)
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import AnyUrl

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import mcp_tool_examples as examples  # noqa: E402

DEFAULT_API = 'https://plantvirusdb.top/api/v1'
READ_ONLY_EXEMPT = {'agent_plan', 'agent_run', 'agent_research'}


def _clip(value, limit):
    """Display preview helper (variable bound, not a data-collection cap)."""
    text = str(value)
    return text if len(text) <= limit else text[:limit]


# ---------------------------------------------------------------------------
# Assertion helpers
# ---------------------------------------------------------------------------

def _path(doc, dotted):
    cur = doc
    for part in dotted.split('.'):
        if isinstance(cur, dict):
            if part not in cur:
                raise KeyError('missing path: %s (at %r)' % (dotted, part))
            cur = cur[part]
        elif isinstance(cur, list):
            cur = cur[int(part)]
        else:
            raise KeyError('cannot descend into %r at %s' % (type(cur).__name__, dotted))
    return cur


def _num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AssertionError('not numeric: %r' % (value,))
    return value


def _check_rows(doc, case, args, expect, text):
    data, meta = doc.get('data'), doc.get('meta')
    assert isinstance(meta, dict), 'missing meta'
    assert isinstance(data, list), 'data is not a list'
    if not expect.get('allow_empty'):
        assert data, 'empty data'
    if expect.get('total_positive'):
        assert _num(meta.get('total', 0)) > 0, 'meta.total is not positive'
    if expect.get('rows_exact') is not None:
        assert len(data) == expect['rows_exact'], 'expected %d rows, got %d' % (
            expect['rows_exact'], len(data))
    if expect.get('rows_at_most') is not None:
        assert len(data) <= expect['rows_at_most'], 'too many rows: %d' % len(data)
    if expect.get('page') is not None:
        assert meta.get('page') == expect['page'], 'meta.page=%r' % (meta.get('page'),)
    if expect.get('fields_only'):
        wanted = {c.strip() for c in str(args['fields']).split(',') if c.strip()}
        for row in data:
            extra = set(row) - wanted
            assert not extra, 'fields= leaked extra columns: %s' % sorted(extra)
    if expect.get('sort_desc'):
        col = expect['sort_desc']
        vals = [_num(r.get(col)) for r in data if r.get(col) is not None]
        assert len(vals) == len(data), 'sort column missing/None in rows'
        assert vals == sorted(vals, reverse=True), 'rows not sorted desc by %s' % col
    if expect.get('ignored_notes'):
        notes = ' '.join(str(n) for n in (meta.get('notes') or [])).lower()
        assert 'ignored' in notes and 'nosuch_column' in notes, \
            'meta.notes did not report the unknown filter: %r' % (meta.get('notes'),)
    return '%d rows, total=%s' % (len(data), meta.get('total'))


def _check_record(doc, case, args, expect, text):
    row = doc.get('data')
    assert isinstance(row, dict), 'data is not an object'
    field = expect['field']
    assert row.get(field) == expect['value'], \
        '%s=%r expected %r' % (field, row.get(field), expect['value'])
    return '%s=%s' % (field, row.get(field))


def _check_fasta(doc, case, args, expect, text):
    assert text.startswith('>'), 'not FASTA: %r' % _clip(text, 40)
    headers = [ln[1:].strip() for ln in text.splitlines() if ln.startswith('>')]
    assert headers, 'no FASTA headers'
    for wanted in expect.get('headers') or []:
        assert any(h.startswith(wanted) for h in headers), \
            'missing header %r in %r' % (wanted, headers)
    body = ''.join(ln for ln in text.splitlines() if not ln.startswith('>'))
    assert re.fullmatch(r'[A-Za-z*\-\.]+', body or ''), 'unexpected sequence characters'
    assert len(body) > 50, 'sequence too short'
    return '%d record(s), %d residues' % (len(headers), len(body))


def _check_seq_json(doc, case, args, expect, text):
    data = doc.get('data')
    rows = data if isinstance(data, list) else [data]
    assert rows and isinstance(rows[0], dict), 'missing data rows'
    row = rows[0]
    assert row.get('accession') and row.get('sequence'), 'missing accession/sequence'
    assert len(row['sequence']) == row['length'], 'length != sequence length'
    return 'accession=%s length=%s' % (row.get('accession'), row.get('length'))


def _check_envelope(doc, case, args, expect, text):
    assert doc.get('truncated') is True, 'not a truncation envelope'
    assert isinstance(doc.get('keys'), list) and doc['keys'], 'missing keys'
    assert doc.get('preview'), 'missing preview'
    return 'keys=%s chars=%s' % (','.join(doc['keys'][0:5]),
                                 doc.get('original_chars'))


def _check_truncated_list(doc, case, args, expect, text):
    if isinstance(doc, list):
        assert doc, 'empty list'
        return '%d rows (fits cap)' % len(doc)
    assert doc.get('truncated') is True, 'oversized list not flagged'
    rows = doc.get('data')
    assert isinstance(rows, list) and rows, 'trimmed list is empty'
    return '%d rows (trimmed)' % len(rows)


def _check_profile(doc, case, args, expect, text):
    assert doc.get('ok') is True, 'ok is not true'
    assert doc.get('canonical'), 'missing canonical'
    assert doc.get('ictv_species'), 'missing ictv_species'
    sections = doc.get('sections')
    assert isinstance(sections, dict) and sections, 'missing sections'
    return 'canonical=%s sections=%d' % (doc['canonical'], len(sections))


def _check_hits(doc, case, args, expect, text):
    data = doc.get('data')
    assert isinstance(data, list), 'data is not a list'
    assert data, 'no hits'
    limit = expect.get('max_hits')
    if limit is not None:
        assert len(data) <= limit, 'returned %d > cap %d' % (len(data), limit)
    return '%d hits' % len(data)


def _check_names(doc, case, args, expect, text):
    data = doc.get('data')
    assert isinstance(data, list), 'data is not a list'
    if not expect.get('allow_empty'):
        assert data, 'no name rows'
        assert any(row.get('ICTV_Name') for row in data), 'rows lack ICTV_Name'
    return '%d name rows' % len(data)


def _check_plan(doc, case, args, expect, text):
    assert doc.get('ok') is True, 'ok is not true'
    plan = doc.get('plan')
    assert isinstance(plan, dict), 'missing plan'
    assert plan.get('plan_id'), 'missing plan_id'
    assert plan.get('requires_confirmation') is True, 'plan is not confirm-gated'
    assert re.fullmatch(r'[0-9a-f]{16,}', str(plan['plan_id'])), 'odd plan_id'
    assert len(str(plan.get('prompt_sha256') or '')) == 64, 'missing prompt_sha256'
    return 'plan=%s type=%s' % (plan['plan_id'][0:12], plan.get('task_type'))


def _check_run(doc, case, args, expect, text):
    assert doc.get('ok') is True, 'ok is not true'
    assert doc.get('status') == 'ok', 'status=%r' % (doc.get('status'),)
    assert doc.get('plan_id'), 'missing plan_id'
    assert isinstance(doc.get('result'), dict), 'missing result'
    return 'tool=%s duration=%sms' % (doc.get('tool'), doc.get('duration_ms'))


def _check_research(doc, case, args, expect, text):
    assert isinstance(doc.get('plan'), dict), 'missing plan'
    run = doc.get('run')
    assert isinstance(run, dict), 'run is null/missing'
    result = run.get('result')
    assert isinstance(result, dict), 'missing run.result'
    assert result.get('answer'), 'empty research answer'
    assert isinstance(result.get('citations'), list), 'missing citations'
    return 'answer=%d chars citations=%d' % (
        len(result['answer']), len(result['citations']))


def _check_log(doc, case, args, expect, text):
    entries = doc.get('entries')
    assert isinstance(entries, list), 'entries is not a list'
    assert entries, 'empty audit log'
    assert len(entries) <= expect['max_entries'], 'limit not clamped'
    for entry in entries:
        assert entry.get('ts') and entry.get('event'), 'entry lacks ts/event'
    return '%d entries' % len(entries)


def _check_catalog(doc, case, args, expect, text):
    modules = doc.get('modules')
    assert isinstance(modules, dict) and modules, 'no modules'
    if args.get('module'):
        assert args['module'] in modules, 'module filter not applied'
    for name, blk in modules.items():
        assert isinstance(blk.get('datasets'), list), '%s lacks datasets' % name
        for item in blk['datasets']:
            assert item.get('endpoint'), '%s dataset lacks endpoint' % name
    return '%d modules, %d datasets' % (
        len(modules), sum(len(b.get('datasets') or []) for b in modules.values()))


def _check_list_rows(doc, case, args, expect, text):
    assert isinstance(doc, list) and doc, 'expected a non-empty JSON list'
    return '%d list rows' % len(doc)


CHECKS = {
    'rows': _check_rows,
    'record': _check_record,
    'fasta': _check_fasta,
    'seq_json': _check_seq_json,
    'envelope': _check_envelope,
    'truncated_list': _check_truncated_list,
    'profile': _check_profile,
    'hits': _check_hits,
    'names': _check_names,
    'plan': _check_plan,
    'run': _check_run,
    'research': _check_research,
    'log': _check_log,
    'catalog': _check_catalog,
    'list_rows': _check_list_rows,
}


def evaluate(text, case, args, expect, is_error):
    """Return (ok, detail). Never raises."""
    try:
        if expect.get('error'):
            needle = expect['error']
            if not is_error:
                return False, 'expected an error containing %r, call succeeded' % needle
            if needle.lower() not in text.lower():
                return False, 'error text lacks %r: %s' % (needle, _clip(text, 200))
            return True, 'error as expected: %s' % _clip(text, 120).replace('\n', ' ')

        if is_error:
            return False, 'unexpected tool error: %s' % _clip(text, 300).replace('\n', ' ')

        doc = None
        if expect.get('json') or expect.get('check') in CHECKS:
            try:
                doc = json.loads(text)
            except ValueError:
                if expect.get('json'):
                    return False, 'response is not JSON: %s' % _clip(text, 200)
                doc = None

        if expect.get('json') and doc is None:
            return False, 'response is not JSON'

        for key in expect.get('keys') or []:
            if not isinstance(doc, dict) or key not in doc:
                return False, 'missing top-level key %r' % key

        for needle in expect.get('contains') or []:
            if needle not in text:
                return False, 'missing substring %r' % needle
        for needle in expect.get('not_contains') or []:
            if needle in text:
                return False, 'forbidden substring present: %r' % needle

        if expect.get('min_len') and len(text) < expect['min_len']:
            return False, 'response too short: %d < %d' % (len(text), expect['min_len'])
        if expect.get('max_len') and len(text) > expect['max_len']:
            return False, 'response too long: %d > %d' % (len(text), expect['max_len'])

        for path, value in (expect.get('eq') or {}).items():
            got = _path(doc, path)
            if got != value:
                return False, '%s=%r expected %r' % (path, got, value)
        for path, value in (expect.get('gte') or {}).items():
            if _num(_path(doc, path)) < value:
                return False, '%s < %s' % (path, value)
        for path, value in (expect.get('lte') or {}).items():
            if _num(_path(doc, path)) > value:
                return False, '%s > %s' % (path, value)

        check = expect.get('check')
        detail = ''
        if check:
            detail = CHECKS[check](doc, case, args, expect, text) or ''
        return True, detail
    except AssertionError as exc:
        return False, str(exc)
    except Exception as exc:                                    # noqa: BLE001
        return False, '%s: %s' % (type(exc).__name__, exc)


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------

class Runner:
    def __init__(self, session, delay):
        self.session = session
        self.delay = delay
        self.results = []
        self.ctx = {'plans': {}}

    def _substitute(self, value):
        if isinstance(value, str):
            m = re.fullmatch(r'\{plans\.([A-Za-z0-9_]+)\}', value)
            if m:
                plan_id = self.ctx['plans'].get(m.group(1))
                if not plan_id:
                    raise RuntimeError('no plan_id recorded for %r' % m.group(1))
                return plan_id
            return value
        if isinstance(value, list):
            return [self._substitute(v) for v in value]
        if isinstance(value, dict):
            return {k: self._substitute(v) for k, v in value.items()}
        return value

    async def call_tool(self, name, args, timeout=180):
        """Call a tool with 429-aware retries."""
        last = None
        for attempt in range(4):
            t0 = time.time()
            try:
                res = await self.session.call_tool(
                    name, args, read_timeout_seconds=timedelta(seconds=timeout))
                text = '\n'.join(getattr(c, 'text', '') for c in res.content
                                 if getattr(c, 'text', None))
                last = (text, bool(res.isError), time.time() - t0)
            except Exception as exc:                            # noqa: BLE001
                last = (str(exc), True, time.time() - t0)
            text, is_error, _ = last
            transient = ('Connection aborted', 'ConnectionResetError',
                         'RemoteDisconnected', 'timed out', 'Read timed out')
            if (is_error and attempt < 2 and name not in ('agent_run', 'agent_research')
                    and any(t in text for t in transient)):
                print('      … transient network error, retrying')
                await asyncio.sleep(2 + attempt * 3)
                continue
            if is_error and ('429' in text or 'rate limited' in text.lower()) and attempt < 3:
                wait = 25 + attempt * 10
                print('      … 429 rate limited, retrying in %ds' % wait)
                await asyncio.sleep(wait)
                continue
            return last
        return last

    async def run_tool_cases(self, name, cases):
        print('\n== %s (%d cases)' % (name, len(cases)))
        for case in cases:
            args = self._substitute(case['args'])
            text, is_error, elapsed = await self.call_tool(name, args)
            ok, detail = evaluate(text, case['case'], args, case['expect'], is_error)
            if ok and name == 'agent_plan' and not is_error:
                try:
                    plan = json.loads(text).get('plan') or {}
                    if plan.get('plan_id'):
                        self.ctx['plans'][case['case']] = plan['plan_id']
                except ValueError:
                    pass
            preview = _clip(' '.join(text.split()), 160)
            self.results.append(dict(
                section='tool', name=name, case=case['case'], args=args,
                doc=case.get('doc', ''), ok=ok, detail=detail,
                elapsed_ms=round(elapsed * 1000), is_error=is_error,
                preview=preview))
            print('  %-5s %-28s %6dms  %s'
                  % ('OK' if ok else 'FAIL', case['case'], elapsed * 1000,
                     detail or preview))
            if self.delay:
                await asyncio.sleep(self.delay)

    async def run_resource_cases(self):
        print('\n== resources (%d cases)' % len(examples.RESOURCES))
        for case in examples.RESOURCES:
            uri = case['uri']
            t0 = time.time()
            text, is_error = '', False
            try:
                res = await self.session.read_resource(AnyUrl(uri))
                text = '\n'.join(getattr(c, 'text', '') for c in res.contents)
                # FastMCP reports template errors as an exception, not contents.
            except Exception as exc:                            # noqa: BLE001
                text, is_error = str(exc), True
            ok, detail = evaluate(text, uri, {}, case['expect'], is_error)
            self.results.append(dict(
                section='resource', name=uri, case=uri, args={},
                doc=case.get('doc', ''), ok=ok, detail=detail,
                elapsed_ms=round((time.time() - t0) * 1000),
                is_error=is_error, preview=_clip(' '.join(text.split()), 160)))
            print('  %-5s %-40s %s' % ('OK' if ok else 'FAIL', uri, detail))
            if self.delay:
                await asyncio.sleep(self.delay)

    async def run_prompt_cases(self):
        print('\n== prompts (%d cases)' % len(examples.PROMPTS))
        for case in examples.PROMPTS:
            t0 = time.time()
            text, is_error = '', False
            try:
                res = await self.session.get_prompt(case['name'], case['args'])
                text = '\n'.join(getattr(m.content, 'text', '')
                                 for m in res.messages)
            except Exception as exc:                            # noqa: BLE001
                text, is_error = str(exc), True
            ok, detail = evaluate(text, case['name'], case['args'],
                                  case['expect'], is_error)
            self.results.append(dict(
                section='prompt', name=case['name'], case=case['name'],
                args=case['args'], doc='', ok=ok, detail=detail,
                elapsed_ms=round((time.time() - t0) * 1000),
                is_error=is_error, preview=_clip(' '.join(text.split()), 160)))
            print('  %-5s %-20s %s' % ('OK' if ok else 'FAIL', case['name'], detail))

    async def run_inventory(self, tools, resources, templates, prompts):
        print('\n== inventory')
        expected = list(examples.EXAMPLES)
        got = [t.name for t in tools.tools]
        missing = [t for t in expected if t not in got]
        extra = [t for t in got if t not in expected]
        checks = [
            ('13 tools registered', len(got) == 13 and not missing and not extra,
             'got=%d missing=%s extra=%s' % (len(got), missing, extra)),
            ('tool descriptions present',
             all(len(t.description or '') >= 40 for t in tools.tools),
             ', '.join('%s:%d' % (t.name, len(t.description or ''))
                       for t in tools.tools if len(t.description or '') < 40) or 'all ok'),
            ('annotations: read-only set',
             all(t.annotations.readOnlyHint is True for t in tools.tools
                 if t.name not in READ_ONLY_EXEMPT)
             and all(t.annotations.readOnlyHint is False for t in tools.tools
                     if t.name in READ_ONLY_EXEMPT),
             ', '.join('%s=%s' % (t.name, t.annotations and t.annotations.readOnlyHint)
                       for t in tools.tools)),
            ('6 resources (3 static + 3 templates)',
             len(resources.resources) == 3 and len(templates.resourceTemplates) == 3,
             '%d static / %d templates' % (len(resources.resources),
                                           len(templates.resourceTemplates))),
            ('3 prompts registered',
             {p.name for p in prompts.prompts} ==
             {p['name'] for p in examples.PROMPTS},
             ', '.join(p.name for p in prompts.prompts)),
        ]
        for label, ok, detail in checks:
            self.results.append(dict(section='inventory', name=label, case=label,
                                     args={}, doc='', ok=ok, detail=detail,
                                     elapsed_ms=0, is_error=False, preview=''))
            print('  %-5s %-34s %s' % ('OK' if ok else 'FAIL', label, detail))


def summarize(results):
    by_name = {}
    for r in results:
        key = r['name']
        stats = by_name.setdefault(key, {'total': 0, 'pass': 0})
        stats['total'] += 1
        stats['pass'] += 1 if r['ok'] else 0
    total = len(results)
    passed = sum(1 for r in results if r['ok'])
    return total, passed, by_name


def write_report(results, api, elapsed, report_dir):
    report_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    total, passed, by_name = summarize(results)
    payload = dict(
        generated=datetime.now(timezone.utc).isoformat(timespec='seconds'),
        api=api, elapsed_s=round(elapsed, 2), total=total, passed=passed,
        failed=total - passed, tools=len(examples.EXAMPLES),
        by_name=by_name, results=results)
    jpath = report_dir / ('mcp_tools_%s.json' % stamp)
    jpath.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding='utf-8')

    lines = [
        '# MCP tool test report — %s' % payload['generated'],
        '',
        '- API: `%s`' % api,
        '- Result: **%d/%d passed** in %.1fs' % (passed, total, elapsed),
        '- Coverage: %d tools, %d resources, %d prompts' % (
            len(examples.EXAMPLES), len(examples.RESOURCES),
            len(examples.PROMPTS)),
        '',
        '## Per tool',
        '',
        '| Tool | Pass | Total |',
        '|---|---|---|',
    ]
    for name in list(examples.EXAMPLES) + ['inventory']:
        if name in by_name:
            s = by_name[name]
            lines.append('| `%s` | %d | %d |' % (name, s['pass'], s['total']))
    failures = [r for r in results if not r['ok']]
    lines += ['', '## Failures', '']
    if failures:
        for r in failures:
            lines.append('- **%s / %s** — %s' % (r['name'], r['case'], r['detail']))
    else:
        lines.append('None.')
    lines += ['', '## Cases', '',
              '| Section | Tool | Case | Result | Detail | ms |',
              '|---|---|---|---|---|---|']
    for r in results:
        lines.append('| %s | `%s` | %s | %s | %s | %s |' % (
            r['section'], r['name'], r['case'], 'OK' if r['ok'] else 'FAIL',
            str(r['detail']).replace('|', '/')[0:120], r['elapsed_ms']))
    mpath = report_dir / ('mcp_tools_%s.md' % stamp)
    mpath.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return jpath, mpath, total, passed


async def amain(opts):
    server = HERE / 'mcp_server.py'
    params = StdioServerParameters(
        command=sys.executable, args=[str(server)],
        env={**os.environ, 'PVDB_API_URL': opts.api,
             'PYTHONIOENCODING': 'utf-8'})
    only = ({s.strip() for s in opts.only.split(',') if s.strip()}
            if opts.only else None)
    selected = {k: v for k, v in examples.EXAMPLES.items()
                if not only or k in only}

    t_start = time.time()
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            info = await session.initialize()
            print('connected: %s | API %s' % (info.serverInfo.name, opts.api))
            tools = await session.list_tools()
            resources = await session.list_resources()
            templates = await session.list_resource_templates()
            prompts = await session.list_prompts()

            runner = Runner(session, opts.delay)
            await runner.run_inventory(tools, resources, templates, prompts)
            for name, cases in selected.items():
                await runner.run_tool_cases(name, cases)
            if not only or 'resources' in only:
                await runner.run_resource_cases()
            if not only or 'prompts' in only:
                await runner.run_prompt_cases()

    total, passed = len(runner.results), sum(1 for r in runner.results if r['ok'])
    elapsed = time.time() - t_start
    jpath, mpath, _, _ = write_report(runner.results, opts.api, elapsed,
                                     HERE / 'test_reports')
    print('\n%d/%d passed in %.1fs' % (passed, total, elapsed))
    print('report: %s' % mpath)
    print('        %s' % jpath)
    return 0 if passed == total else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api', default=os.environ.get('PVDB_API_URL', DEFAULT_API),
                        help='API base URL (default: env PVDB_API_URL or live)')
    parser.add_argument('--only', default='',
                        help='comma-separated tool names (also resources,prompts)')
    parser.add_argument('--delay', type=float, default=0.35,
                        help='seconds between calls (rate-limit politeness)')
    return asyncio.run(amain(parser.parse_args(argv)))


if __name__ == '__main__':
    sys.exit(main())
