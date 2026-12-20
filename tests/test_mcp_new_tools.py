# -*- coding: utf-8 -*-
"""Tests for the 13 MCP tools added in the 37-tool registry.

Run: python -m pytest tests/test_mcp_new_tools.py -q
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
API = ROOT / "src/web/api_gateway"
if str(API) not in sys.path:
    sys.path.insert(0, str(API))

from agent_runtime.pvdb_tools import ApiClient, build_registry  # noqa: E402
from agent_runtime.registry import CallContext  # noqa: E402
from agent_runtime.tasks import TaskStore  # noqa: E402

NEW_TOOLS = {
    "suggest_names", "search_primers", "search_diseases", "get_control_measures",
    "get_molecular_phylogeny", "sequence_stats", "wait_for_analysis", "get_analysis_events",
    "knowledge_query", "docking_catalog", "sra_query", "design_primers", "classify_contigs",
}
MUTATING_NEW = {"design_primers", "classify_contigs"}


class FakeApi:
    def __init__(self, responses=None):
        self.responses = responses or {}
        self.calls = []

    def get_json(self, path, params=None):
        self.calls.append((path, dict(params or {})))
        val = self.responses.get(path, {"meta": {}, "data": []})
        if callable(val):
            return val(path, params or {})
        return val

    def get_text(self, path, params=None):
        self.calls.append((path, dict(params or {})))
        return ">x\nACGT\n"

    def get_text_url(self, url, params=None, accept=None):
        self.calls.append((url, dict(params or {})))
        val = self.responses.get(url, "col1,col2\n1,2\n")
        if callable(val):
            return val(url, params or {})
        return val

    def get_json_url(self, url, params=None):
        self.calls.append((url, dict(params or {})))
        val = self.responses.get(url, {"items": [], "total": 0, "rows": []})
        if callable(val):
            return val(url, params or {})
        return val

    def post_json(self, url, payload, timeout=None):
        self.calls.append((url, dict(payload or {})))
        val = self.responses.get(url, {"answer": "ok"})
        if callable(val):
            return val(url, payload or {})
        return val

    def post_form(self, url, data=None, files=None, timeout=None):
        self.calls.append((url, {"data": dict(data or {}), "files": list(files or [])}))
        val = self.responses.get(url, {"job_id": "job_test", "status": "submitted"})
        if callable(val):
            return val(url, data or {})
        return val


def _registry(tmp_path, api=None, store=None):
    store = store or TaskStore(str(tmp_path / "tasks.db"))
    return build_registry(api=api or FakeApi(), task_store=store), store


def _call(reg, name, args=None, token="tok_test"):  # check_secrets: ignore (test placeholder)
    text, err = reg.call(name, args or {}, CallContext(token_id=token))
    return json.loads(text), err


def test_registry_has_66_tools_and_new_tools_are_read_only(tmp_path):
    reg, _ = _registry(tmp_path)
    names = set(reg.names())
    assert len(names) == 66
    assert {'seqkit_stats','seqkit_file_info','seqkit_validate','seqkit_report'} <= names
    assert NEW_TOOLS <= names
    for name in NEW_TOOLS:
        tool = reg.get(name)
        assert tool is not None
        assert tool.read_only is (name not in MUTATING_NEW)
        assert tool.idempotent is (name not in MUTATING_NEW)
        assert tool.destructive is False
        assert tool.title and len(tool.description) >= 20
        assert tool.help_url and tool.help_url.startswith("/help/")
        # unknown args rejected before the handler runs
        env, err = _call(reg, name, {"__unknown__": 1})
        assert err is True and env["error"]["code"] == "invalid_arguments"


def test_wisp_readonly_catalog(tmp_path, monkeypatch):
    from agent_runtime import wisp_literature as wl
    from agent_runtime.skills import load_builtin_skills, select_skills
    reg, _ = _registry(tmp_path)
    names = [name for name in reg.names() if name.startswith(('arxiv_', 'openalex_', 'crossref_', 'europepmc_'))]
    assert len(names) == 11
    for name in names:
        assert reg.get(name).read_only and _call(reg, name, {'url': 'bad'})[1]
    for args in ({'query': 'x', 'max_records': 11}, {'query': ''}):
        assert _call(reg, 'openalex_search_works', args)[1]
    assert _call(reg, 'openalex_get_work', {'work_id': 'https://example.org/'})[1]
    calls = []

    def fake(url, params):
        calls.append((url, params))
        return {'results': [{'title': 'Paper', 'is_retracted': True}], 'meta': {'count': 15}}

    monkeypatch.setattr(wl, '_fetch', fake)
    env, err = _call(reg, 'openalex_search_works', {'query': 'test', 'year_from': 2020})
    assert not err and env['data']['data'][0]['retracted']
    assert '2020-01-01' in calls[-1][1]['filter']
    monkeypatch.setattr(wl, '_arxiv_next', time.monotonic() + 30)
    env, err = _call(reg, 'arxiv_search', {'query': 'metadata'})
    assert not err and 'fallback' in env['provenance']['source']
    assert calls[-1][1]['filter'] == 'locations.source.id:S4306400194'
    skills = load_builtin_skills(Path(__file__).resolve().parents[1] / 'skills')
    for query, suffix in [('文献综述','literature-review'), ('引用核查','citation-check'),
                          ('研究交接','research-handoff'), ('引文网络','citation-map'), ('证据审计','evidence-audit')]:
        assert 'wisp-' + suffix in [s['name'] for s in select_skills(query, '', skills)[0]]


def test_wisp_pubmed_ols(tmp_path, monkeypatch):
    from agent_runtime import wisp_literature as wl
    from agent_runtime.skills import load_builtin_skills, select_skills

    reg, _ = _registry(tmp_path)
    for name in ('pubmed_search', 'pubmed_fetch', 'ols_terms', 'ols_ontologies'):
        assert reg.get(name).read_only and _call(reg, name, {'url': 'bad'})[1]
    assert _call(reg, 'ols_ontologies', {'ontology': '../bad'})[1]
    assert _call(reg, 'pubmed_fetch', {'pmid': 'non-numeric'})[1]

    def fake(url, params):
        if 'esearch' in url:
            return {'esearchresult': {'count':'12','idlist':['123']}}
        if 'esummary' in url:
            return {'result': {'123': {'title':'Example','articleids':[{'idtype':'doi','value':'10.1234/test'}]}}}
        if url.endswith('ontologies/po'):
            return {'ontologyId':'po','config':{'title':'Plant Ontology'}}
        assert params['ontology'] == 'po'
        return {'response': {'numFound':1,'docs':[{'label':'leaf','obo_id':'PO:1','description':['test']}]}}

    monkeypatch.setattr(wl, '_fetch', fake)
    env, err = _call(reg,'pubmed_search',{'query':'metadata'})
    assert not err and env['data']['meta']['total'] == 12 and env['data']['meta']['returned'] == 1
    assert _call(reg,'pubmed_fetch',{'pmid':'123'})[0]['data']['data'][0]['doi'] == '10.1234/test'
    assert _call(reg,'ols_terms',{'query':'leaf','ontology':'PO'})[0]['data']['data'][0]['identifier'] == 'PO:1'
    assert _call(reg,'ols_ontologies',{'ontology':'PO'})[0]['data']['data'][0]['title'] == 'Plant Ontology'
    skills = load_builtin_skills(Path(__file__).resolve().parents[1] / 'skills')
    for query, key in [('论文精读','pdf-explore'),('组会汇报','journal-club'),('图表审查','figure-review'),
                       ('论文叙事','paper-narrative'),('术语映射','ontology-lookup'),
                       ('科研诚信','integrity-review'),('分析工作流','analysis-plan')]:
        assert 'wisp-'+key in [s['name'] for s in select_skills(query,'',skills)[0]]


def test_file_summaries(tmp_path, monkeypatch):
    from agent_runtime import seqkit_summary as sq
    from agent_runtime.agent_loop import _build_display
    from types import SimpleNamespace

    def fake(cmd, **kwargs):
        assert cmd[1:] == ['stats', '-T', '-j', '1']
        assert kwargs['input'] == b'>sample\nNNNN'
        return SimpleNamespace(stdout=b'format\tnum_seqs\tsum_len\tmin_len\tavg_len\tmax_len\nFASTA\t1\t4\t4\t4\t4\n')

    monkeypatch.setattr(sq.subprocess, 'run', fake)
    reg, _ = _registry(tmp_path)
    assert _call(reg, 'seqkit_stats', {'path': 'x'})[1]
    assert not _call(reg, 'seqkit_validate', {'text': '@a\nNN\n+\n!'})[0]['data']['metrics']['valid']
    for mode in ('file_info', 'validate', 'stats', 'report'):
        data, err = _call(reg, 'seqkit_' + mode, {'text': '>sample\nNNNN'})
        assert not err and data['data']['metrics']['records'] == 1
    assert 'NNNN' not in json.dumps(data['data'])
    assert 'text_sha256' in data['data']['csv'] and '<table' in data['data']['html']
    files = [{'text_content': '>sample\nNNNN', 'size': 14}, {'truncated': True}]
    chat = build_registry(api=FakeApi(), task_store=TaskStore(str(tmp_path/'chat.db')), seqkit_uploads=files)
    assert _call(chat, 'seqkit_report', {'text': 'ignored'})[1]
    assert _call(chat, 'seqkit_report', {'attachment': 2})[1]
    assert _call(chat, 'seqkit_report', {'attachment': 3})[1]
    text, err = chat.call('seqkit_report', {})
    card = _build_display('seqkit_report', text)
    assert not err and card['type'] == 'file_summary' and card['metrics']['upload_bytes'] == 14


def test_seqkit_all_stats(tmp_path, monkeypatch):
    from agent_runtime import seqkit_summary as sq
    from types import SimpleNamespace

    def fake(cmd, **kwargs):
        assert cmd[1:] == ['stats', '-T', '-j', '1', '-a']
        fmt = 'FASTQ' if kwargs['input'].startswith(b'@') else 'FASTA'
        header = 'format type num_seqs sum_len min_len avg_len max_len Q1 Q2 Q3 sum_gap N50 N50_num Q20(%) Q30(%) AvgQual GC(%) sum_n'
        values = fmt + ' DNA 1 4 4 4.0 4 4 4 4 0 4 1 0 0 0.00 0.00 4'
        return SimpleNamespace(stdout=(header + '\n' + values).replace(' ', '\t').encode())

    monkeypatch.setattr(sq.subprocess, 'run', fake)
    reg, _ = _registry(tmp_path)
    args = {'text': '>sample\nNNNN', 'all_stats': True}
    env, err = _call(reg, 'seqkit_stats', args)
    assert not err and env['data']['metrics']['N50'] == 4
    assert 'AvgQual' not in env['data']['metrics']
    assert _call(reg, 'seqkit_validate', args)[1]
    assert _call(reg, 'seqkit_stats', dict(args, all_stats='true'))[1]
    files = [{'text_content': '@test\nNNNN\n+\n!!!!', 'size': 18}]
    chat = build_registry(api=FakeApi(), task_store=TaskStore(str(tmp_path/'chat.db')), seqkit_uploads=files)
    env, err = _call(chat, 'seqkit_report', {'all_stats': True})
    assert not err and env['data']['metrics']['AvgQual'] == 0
    assert 'Q30(%)' in env['data']['csv'] and 'N50' in env['data']['html']


def test_suggest_names_params_and_envelope(tmp_path):
    api = FakeApi({"suggest": {"meta": {"q": "TYLCV", "returned": 1},
                               "data": [{"label": "Tomato yellow leaf curl virus", "type": "virus"}]}})
    reg, _ = _registry(tmp_path, api)
    env, err = _call(reg, "suggest_names", {"q": "TYLCV", "type": "virus", "limit": 5})
    assert err is False
    assert env["data"]["meta"]["q"] == "TYLCV"
    assert api.calls[-1] == ("suggest", {"q": "TYLCV", "limit": 5, "type": "virus"})
    assert env["provenance"]["snapshot"]["checked_on"]
    env2, err2 = _call(reg, "suggest_names", {"q": "x", "limit": 999})
    assert err2 is True and env2["error"]["code"] == "invalid_arguments"


def test_search_primers_and_diseases_and_control(tmp_path):
    api = FakeApi({
        "primers/catalog": {"meta": {"total": 1}, "data": [{"Species": "x"}]},
        "diseases": {"meta": {"total": 2}, "data": [{"name": "d"}]},
        "control/records": {"meta": {"total": 3}, "data": [{"action_text": "a"}]},
    })
    reg, _ = _registry(tmp_path, api)
    env, err = _call(reg, "search_primers", {
        "q": "TYLCV", "filters": {"Family": "Geminiviridae"}, "page": 2, "page_size": 40})
    assert err is False and env["data"]["meta"]["total"] == 1
    path, params = api.calls[-1]
    assert path == "primers/catalog"
    assert params == {"family": "Geminiviridae", "q": "TYLCV", "page": 2, "page_size": 40}
    # Filter keys are validated and forwarded in canonical form only.
    env, err = _call(reg, "search_primers", {
        "filters": {"Family ": "Geminiviridae", "METHOD": "PCR"}})
    assert err is False
    assert api.calls[-1][1] == {"family": "Geminiviridae", "method": "PCR",
                                "page": 1, "page_size": 10}
    bad, berr = _call(reg, "search_primers", {"filters": {"bad column": "x"}})
    assert berr is True and bad["error"]["code"] == "invalid_arguments"
    bad, berr = _call(reg, "search_primers",
                      {"filters": {"Family": "A", "family": "B"}})
    assert berr is True and bad["error"]["code"] == "invalid_arguments"

    env, err = _call(reg, "search_diseases", {
        "q": "mosaic", "virus": "Tobamovirus tabaci", "evidence": "supported",
        "page": 1, "page_size": 5})
    assert err is False
    path, params = api.calls[-1]
    assert path == "diseases" and params["q"] == "mosaic" and params["evidence"] == "supported"
    assert params["page_size"] == 5

    env, err = _call(reg, "get_control_measures", {
        "q": "quarantine", "virus": "x", "category": "quarantine",
        "evidence": ["official_status", "datasheet_quote"], "page_size": 100})
    assert err is False
    path, params = api.calls[-1]
    assert path == "control/records"
    assert params["evidence"] == "official_status,datasheet_quote"
    assert params["category"] == "quarantine" and params["page_size"] == 100


def test_get_molecular_phylogeny_summarizes_tree_payload(tmp_path):
    api = FakeApi({
        "phylo/molecular/Potyviridae": {
            "meta": {"n_trees": 2},
            "data": {"family": "Potyviridae", "generated": "2026-12-01", "trees": [
                {"id": "Potyviridae|Fig3", "fig": "3", "file": "f.txt",
                 "url": "https://ictv.global/tree", "bytes": 123,
                 "stats": {"leaves": 208, "supportMed": 0.9},
                 "tree": {"n": "root", "very": "large"}},
                {"id": "Potyviridae|Fig4", "fig": "4", "url": "https://ictv.global/tree4",
                 "bytes": 456, "stats": {"leaves": 50}},
            ]},
        }
    })
    reg, _ = _registry(tmp_path, api)
    env, err = _call(reg, "get_molecular_phylogeny", {"family": "Potyviridae"})
    assert err is False
    data = env["data"]
    assert data["family"] == "Potyviridae" and data["n_trees"] == 2
    assert data["trees"][0]["stats"]["leaves"] == 208
    assert "tree" not in data["trees"][0]
    assert "exploratory" in " ".join(env.get("notes") or data.get("notes") or []).lower()

    missing, merr = _call(reg, "get_molecular_phylogeny", {"family": "Nopeviridae"})
    assert merr is False  # upstream empty-looking payload still wraps (FakeApi)
    # unknown family in real API raises not_found via ApiClient; handler passes through


def test_sequence_stats_detects_gc_and_orfs(tmp_path):
    reg, _ = _registry(tmp_path)
    fasta = ">s1 forward\nATGAAATAA\n>s2\nGGGGCCCCNN\n"
    env, err = _call(reg, "sequence_stats", {"sequences": fasta, "min_orf_nt": 6})
    assert err is False
    data = env["data"]
    assert data["summary"]["n_sequences"] == 2
    assert data["summary"]["total_nt"] == 19
    s1, s2 = data["sequences"]
    assert s1["id"] == "s1" and s1["length_nt"] == 9
    assert s1["gc_pct"] == 11.11 and s1["orf_count"] >= 1
    assert s1["longest_orf"]["strand"] == "+"
    assert s1["longest_orf"]["length_nt"] == 9
    assert s1["longest_orf"]["length_aa"] == 2
    assert s2["gc_pct"] == 80.0 and s2["n_pct"] == 20.0
    assert s2["ambiguous_bases"] == 2

    # list input + reverse-strand ORF (reverse complement of ATGAAATAA is TTATTTCAT)
    env2, err2 = _call(reg, "sequence_stats", {
        "sequences": [{"id": "rev", "sequence": "TTATTTCAT"}], "min_orf_nt": 6})
    assert err2 is False
    orf = env2["data"]["sequences"][0]["longest_orf"]
    assert orf["strand"] == "-" and orf["length_nt"] == 9

    bad, berr = _call(reg, "sequence_stats", {"sequences": ">p\nMKTLLL\n"})
    assert berr is True and bad["error"]["code"] == "invalid_arguments"
    toolong, terr = _call(reg, "sequence_stats", {"sequences": ">x\n" + "A" * 20001})
    assert terr is True and toolong["error"]["code"] == "invalid_arguments"


def test_wait_for_analysis_and_task_events_ownership(tmp_path):
    store = TaskStore(str(tmp_path / "tasks.db"))
    task, _ = store.submit("tok_test", "wait test", kind="analyze",
                           input={"tool": "end_to_end", "fasta_sha256": "abc"})
    tid = task["task_id"]
    api = FakeApi()
    reg, _ = _registry(tmp_path, api, store)

    env, err = _call(reg, "wait_for_analysis", {
        "task_id": tid, "timeout_seconds": 0.1, "poll_interval_seconds": 0.25})
    assert err is False
    assert env["data"]["status"] == "queued" and env["data"]["timed_out"] is True
    assert env["data"]["waited_seconds"] >= 0

    store.update("tok_test", tid, status="completed", progress=100, stage="done")
    env, err = _call(reg, "wait_for_analysis", {
        "task_id": tid, "timeout_seconds": 2, "poll_interval_seconds": 0.25})
    assert err is False and env["data"]["timed_out"] is False
    assert env["data"]["status"] == "completed" and env["data"]["progress"] == 100

    events_env, err = _call(reg, "get_analysis_events", {"task_id": tid, "limit": 10})
    assert err is False
    events = events_env["data"]["events"]
    assert events_env["data"]["count"] == len(events) >= 1
    assert events[0]["event"] == "submitted"

    # token isolation
    other, oerr = _call(reg, "get_analysis_events", {"task_id": tid}, token="other")
    assert oerr is True and other["error"]["code"] == "not_found"
    missing, merr = _call(reg, "wait_for_analysis", {"task_id": "task_" + "0" * 24})
    assert merr is True and missing["error"]["code"] == "not_found"

    # bad timeout rejected by schema
    bad, berr = _call(reg, "wait_for_analysis", {"task_id": tid, "timeout_seconds": 500})
    assert berr is True and bad["error"]["code"] == "invalid_arguments"


def test_knowledge_docking_sra_tools(tmp_path):
    api = FakeApi({
        "http://knowledge.test/query": {
            "answer": "TYLCV is a begomovirus transmitted by Bemisia tabaci [1].",
            "sources": [{"ref": 1, "title": "ICTV", "url": "/viruspage/?name=TYLCV"}],
            "route": "hybrid", "citation_valid": True,
        },
        "http://docking.test/api/catalog/receptors": {
            "total": 2, "items": [{"id": "r1", "name": "CP"}, {"id": "r2", "name": "Rep"}]},
        "http://sra.test/api/virus": {"total": 1, "rows": [{"virus": "TYLCV", "runs": 4}]},
        "http://sra.test/api/plant": {"total": 1, "rows": [{"taxon": "Solanum", "runs": 9}]},
    })
    reg, _ = _registry(tmp_path, api)
    # build with custom URLs via env is not needed for default build; directly test helpers
    from agent_runtime import pvdb_tools as pt
    out = pt._knowledge_query(api, "http://knowledge.test", {"query": "How is TYLCV transmitted?", "deep": True})
    assert out["answer"].startswith("TYLCV") and out["source_count"] == 1
    assert api.calls[-1] == ("http://knowledge.test/query", {"query": "How is TYLCV transmitted?", "deep": True})

    env, err = _call(reg, "knowledge_query", {"query": "x"}) if False else (None, None)
    # via registry requires build_registry with URLs; test kwarg plumbing separately
    api2 = FakeApi({
        "http://k.test/query": {"answer": "A", "sources": []},
        "http://p.test/api/design/upload": {"job_id": "primer_job_1", "status": "submitted"},
        "http://m.test/identify/classify": {"job_id": "meta_job_1", "status": "queued"},
        "http://d.test/api/catalog/receptors": {"total": 1, "items": [{"id": "r1"}]},
        "http://s.test/api/virus": {"total": 1, "rows": [{"virus": "x"}]},
        "http://s.test/api/plant": {"total": 1, "rows": [{"taxon": "y"}]},
    })
    store = TaskStore(str(tmp_path / "tasks2.db"))
    reg2 = build_registry(api=api2, task_store=store,
                          knowledge_url="http://k.test", primer_url="http://p.test",
                          identify_url="http://m.test", docking_url="http://d.test",
                          sra_url="http://s.test")
    k, kerr = _call(reg2, "knowledge_query", {"query": "What is TMV?"})
    assert kerr is False and k["data"]["answer"] == "A"
    d, derr = _call(reg2, "docking_catalog", {"kind": "receptors", "query": "coat", "limit": 5})
    assert derr is False and d["data"]["total"] == 1 and d["data"]["kind"] == "receptors"
    s, serr = _call(reg2, "sra_query", {"query": "TYLCV", "side": "plant", "rank": "genus", "limit": 3})
    assert serr is False and s["data"]["side"] == "plant"
    assert api2.calls[-1] == ("http://s.test/api/plant", {"level": "genus", "q": "TYLCV", "limit": 3})
    s2, serr2 = _call(reg2, "sra_query", {"query": "TYLCV"})
    assert serr2 is False and api2.calls[-1] == ("http://s.test/api/virus", {"rank": "species", "q": "TYLCV", "limit": 10})

    dp, dperr = _call(reg2, "design_primers", {
        "fasta": ">s1\nATGAAATAA\n", "species": "Test virus", "num_pairs": 3,
        "prod_min": 100, "prod_max": 500})
    assert dperr is False and dp["data"]["job_id"] == "primer_job_1"
    assert api2.calls[-1][0] == "http://p.test/api/design/upload"
    assert api2.calls[-1][1]["data"]["species_name"] == "Test virus"
    cc, ccerr = _call(reg2, "classify_contigs", {"fasta": ">c1\nACGTACGTACGT\n"})
    assert ccerr is False and cc["data"]["job_id"] == "meta_job_1"
    assert api2.calls[-1][0] == "http://m.test/identify/classify"

    bad, berr = _call(reg2, "design_primers", {"fasta": "not fasta"})
    assert berr is True and bad["error"]["code"] == "invalid_arguments"
    bad2, b2err = _call(reg2, "design_primers", {"fasta": ">s\nACGT\n", "prod_min": 900, "prod_max": 100})
    assert b2err is True and bad2["error"]["code"] == "invalid_arguments"


def test_sra_and_serratus_tools(tmp_path):
    api = FakeApi({
        "http://s.test/api/summary": {"meta": {"plant_runs": "3110873"}, "virus_host_stats": 10},
        "http://s.test/api/candidates": lambda url, p: {
            "total": 2, "rows": [{"acc": "SRR1", "tier": "A"}] * (2 if p.get("n") == 2 else 1)},
        "http://s.test/api/triple": {
            "total": 3, "summary": [{"name": "x"}], "by_taxon": [{"name": "t1"}],
            "by_country": [{"country": "China"}], "rows": [{"acc": "SRR1"}]},
        "http://s.test/api/taxon_search": {
            "results": [{"name": "Oryza sativa", "level": "species", "href": "/sra/x"}]},
        "http://ser.test/serratus/api/overview": {
            "families": ["Potyviridae"], "windows": ["45-89", "90-100"],
            "rows": [{"family": "Potyviridae", "n": 10}]},
        "http://ser.test/serratus/api/candidates": {
            "total": 1, "page": 1, "rows": [{"run_id": "SRR9", "family": "Potyviridae"}]},
        "http://ser.test/serratus/api/hostagg": [{"organism": "Zea mays", "runs": 4, "cand": 8}],
        "http://ser.test/serratus/api/countries": [{"country": "China", "runs": 5, "cand": 9}],
        "http://ser.test/serratus/api/plant_host": [{"name": "Poaceae", "runs": 7, "cand": 12}],
        "http://ser.test/serratus/api/family.csv":
            "family,category,rdrp,plant_contigs\nPotyviridae,RNA,1,200\nTymoviridae,RNA,0,5\n",
        "http://ser.test/serratus/api/otu.csv":
            "otu,consensus_family,genus_state,best_len\n1,Potyviridae,genus_confirmed_plant,2685\n",
        "http://ser.test/serratus/api/novel_otu.csv":
            "otu,consensus_family,genus_state,tier,best_len\n19,Potyviridae,genus_unassigned,A,2362\n",
        "http://ser.test/serratus/api/contig_seq/SRR1.c1": ">SRR1.c1\nACGT\n",
    })
    store = TaskStore(str(tmp_path / "tasks_sra.db"))
    reg = build_registry(api=api, task_store=store, sra_url="http://s.test",
                         serratus_url="http://ser.test")
    env, err = _call(reg, "sra_summary", {})
    assert err is False and env["data"]["meta"]["plant_runs"] == "3110873"
    assert api.calls[-1] == ("http://s.test/api/summary", {})

    env, err = _call(reg, "sra_candidates", {"side": "insect", "tier": "A", "q": "rice", "limit": 2})
    assert err is False and env["data"]["total"] == 2 and len(env["data"]["rows"]) == 2
    assert api.calls[-1] == ("http://s.test/api/candidates",
                             {"side": "insect", "n": 2, "tier": "A", "q": "rice"})

    env, err = _call(reg, "sra_triples", {"side": "plant", "limit": 1})
    assert err is False and env["data"]["summary"][0]["name"] == "x"
    assert env["data"]["by_country"][0]["country"] == "China"

    env, err = _call(reg, "sra_taxon_search", {"q": "Oryza", "kind": "host", "side": "plant"})
    assert err is False and env["data"]["results"][0]["name"] == "Oryza sativa"

    env, err = _call(reg, "serratus_query", {"view": "overview"})
    assert err is False and env["data"]["families"] == ["Potyviridae"]

    env, err = _call(reg, "serratus_query", {"view": "candidates", "family": "Potyviridae",
                                             "q": "maize", "limit": 10})
    assert err is False and env["data"]["total"] == 1
    path, params = api.calls[-1]
    assert path == "http://ser.test/serratus/api/candidates"
    assert params["family"] == "Potyviridae" and params["q"] == "maize" and params["page"] == 1

    env, err = _call(reg, "serratus_query", {"view": "hosts"})
    assert err is False and env["data"]["rows"][0]["organism"] == "Zea mays"
    env, err = _call(reg, "serratus_query", {"view": "countries"})
    assert err is False and env["data"]["rows"][0]["country"] == "China"
    env, err = _call(reg, "serratus_query", {"view": "plant_hosts", "agg": "species"})
    assert err is False and env["data"]["rows"][0]["name"] == "Poaceae"

    env, err = _call(reg, "serratus_query", {"view": "family", "family": "Potyviridae"})
    assert err is False and env["data"]["total"] == 1 and env["data"]["rows"][0]["family"] == "Potyviridae"
    env, err = _call(reg, "serratus_query", {"view": "novel_otus", "family": "Potyviridae", "tier": "A"})
    assert err is False and env["data"]["rows"][0]["tier"] == "A"
    assert api.calls[-1] == ("http://ser.test/serratus/api/novel_otu.csv",
                             {"family": "Potyviridae", "tier": "A"})

    env, err = _call(reg, "serratus_sequence", {"kind": "contig", "id": "SRR1.c1"})
    assert err is False and env["data"]["fasta"].startswith(">SRR1.c1")
    bad, berr = _call(reg, "serratus_sequence", {"kind": "otu", "id": "../etc"})
    assert berr is True and bad["error"]["code"] == "invalid_arguments"
