"""PVDP QA contract checks. They test data and routing, not LLM answer quality."""
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src/web/api_gateway'))
from agent_runtime.pvdp_reference import dashboard, dictionary, identity, label_result, qa_route
from agent_runtime.envelope import ToolError
from agent_runtime.registry import ToolRegistry
from agent_runtime.pvdp_reference import register_reference


@pytest.fixture
def names(tmp_path):
    (tmp_path/'name_mapping.tsv').write_text(
        'Lookup_Key\tICTV_Name\tCommon_Name\tAbbreviation\n'
        'tswv\tOrthotospovirus tomatomaculae\ttomato spotted wilt virus\tTSWV\n'
        'tomato spotted wilt virus\tOrthotospovirus tomatomaculae\ttomato spotted wilt virus\tTSWV\n'
        'Kromnek Virus\tOrthotospovirus tomatomaculae\tKromnek Virus\t\n'
        'abc\tSpecies One\tName One\tABC\nabc\tSpecies Two\tName Two\tABC\n', encoding='utf8')
    (tmp_path/'virus_names_zh.tsv').write_text(
        'Zh_Name\tEnglish_Key\tKind\tTarget\n番茄斑萎病毒\ttomato spotted wilt virus\tspecies\tOrthotospovirus tomatomaculae\n',
        encoding='utf8')
    return tmp_path


@pytest.mark.parametrize('query', ['TSWV','tswv','番茄斑萎病毒','Kromnek Virus','Tomato spotted wilt virus',
                                   'Orthotospovirus tomatomaculae'])
def test_profile_label_only(query, names):
    old = dict(canonical='kromnek virus', ictv_species='orthotospovirus tomatomaculae', sections={'example':3})
    result = label_result(old, query, names, profile=True)
    assert result['canonical'] == 'tomato spotted wilt virus'
    assert result['identity']['abbreviation'] == 'TSWV'
    assert result['sections'] == old['sections'] and old['canonical'] == 'kromnek virus'


def test_no_false_merges(names):
    assert identity('ABC', names)['status'] == 'ambiguous'
    assert not identity('TSWV isolate 1', names)
    row = label_result({'ictv_species':'Other', 'canonical':'Other'}, 'TSWV', names, True)
    assert row['identity']['status']=='conflict' and row['canonical']=='Other'


@pytest.mark.parametrize('question,tool', [
    ('TSWV 的历史名称和缩写是什么？','resolve_virus_name'),
    ('Which alias is used by PVDP?', 'resolve_virus_name'),
    ('参考库按发布年份统计','pvdp_dashboard'), ('全库的长度分布','pvdp_dashboard'),
    ('Plot by collection year','pvdp_dashboard'),('生成平台统计图','pvdp_dashboard'),
    ('结果文件描述的是什么？', 'pvdp_output_guide'),('Explain the report columns','pvdp_output_guide'),
    ('reference.names 的主键是什么？','pvdp_dictionary'),('What is the primary key?','pvdp_dictionary'),
    ('如何核对文献？','pubmed_fetch'),('PubMed 最近论文','pubmed_search'),
    ('PVDP 病毒档案','virus_profile'),('这条 DOI 对吗？','crossref_get_work'),
])
def test_qa_plan(question,tool):
    assert qa_route(question,{tool}) == [tool]
    assert not qa_route(question, set())


def test_scope_and_dictionary():
    d = dashboard({'full':{'kpis':{'sequences':20},'topFamilies':[['A',4],['B',6]]}},'full','topFamilies')
    assert (d['meta']['total'],d['meta']['group_sum'],d['meta']['record_count'])==(2,10,20)
    assert 'Partial' in d['meta']['notes'][0]
    with pytest.raises(ToolError):
        dashboard({},'ref','topFamilies')
    meta={'endpoint':'/api/v1/demo/rows','pk':'Taxid','count':90,'columns':['Taxid','Family'],'filter':['Family']}
    view=dictionary({'modules':{'demo':{'datasets':[meta]}}},'demo.rows')
    assert view['meta']['record_count']==90 and view['meta']['total']==2
    assert view['data'][0]['primary_key'] and view['data'][1]['filterable']


def test_output_guide_uses_actual_manifest():
    path=ROOT/'data/site/analysis_tools.json'
    if not path.exists():
        pytest.skip('Production manifest not present in this checkout')
    schema=json.loads(path.read_text(encoding='utf8'))
    reg=ToolRegistry();register_reference(reg,None,schema)
    for spec in schema['tools']:
        text,err=reg.call('pvdp_output_guide',{'tool':spec['id']})
        assert not err and len(json.loads(text)['data']['data']) == len(spec['outputs'])
    assert reg.call('pvdp_output_guide', {'tool':'unknown'})[1]


def test_guide_is_synced_and_unknown_is_explicit():
    from agent_runtime.pvdp_reference import FIELD_ZH, UNITS, STAT_RULES
    notes = json.loads((ROOT/'src/web/site/agent/field-notes.json').read_text(encoding='utf8'))
    assert notes == dict(fields=FIELD_ZH, units=UNITS, policies=STAT_RULES)
    record = dict(endpoint='/api/v1/reference/names', columns=['ICTV_Name', 'Unknown'], count=8)
    result = dictionary({'modules':{'reference':{'datasets':[record]}}}, 'reference.names')
    assert result['meta']['documented_fields'] == 1
    assert '别名' in result['meta']['counting_unit']
    assert result['data'][1]['meaning_zh'] == ''
    assert 'pvdp_dictionary' in qa_route('reference.names 统计口径', ['pvdp_dictionary'])


def test_hidden_key_and_duplicate_columns():
    record = dict(endpoint='/api/v1/regulatory/status', pk='status_id',columns=['section','section',''])
    view = dictionary({'modules':{'regulatory':{'datasets':[record]}}}, 'regulatory.status')
    assert view['meta']['declared_primary_key']=='status_id'
    assert not view['meta']['pk_visible'] and view['meta']['distinct_named_fields']==1
    assert '辖区' in view['meta']['statistics_policy']


def test_full_table_denominator(tmp_path):
    import sqlite3
    from agent_runtime.pvdp_reference import full_counts
    rec={'endpoint':'/api/v1/literature/papers','pk':'pmid','count':100}
    with sqlite3.connect(tmp_path/'ds_literature.papers.db') as db:
        db.execute('CREATE TABLE t(pmid TEXT)')
        db.executemany('INSERT INTO t VALUES(?)',[(str(i),) for i in range(120)]+[(' 9 ',),('',),(None,)])
    result=full_counts(rec,tmp_path)
    assert (result['denominator'],result['distinct'],result['duplicates'],result['missing'])==(123,120,1,2)
    assert not result['consistent']
    assert full_counts(dict(rec,pk=None),tmp_path)['distinct'] is None


def test_structured_intersection_and_composite_key(tmp_path):
    import sqlite3
    from agent_runtime.pvdp_reference import structured_counts
    tables=[]
    for suffix,rows in [('papers',[('1','A','2025'),('1','A','2025'),('2','B','2025'),('','A','2025'),('3','A','2024')]),
                        ('curated',[('1','A','2025'),('4','A','2025')])]:
        with sqlite3.connect(tmp_path/('ds_literature.'+suffix+'.db')) as db:
            db.execute('create table t(pmid text,journal text,year text)')
            db.executemany('insert into t values(?,?,?)',rows)
        tables.append(dict(endpoint='/api/v1/literature/'+suffix,pk='pmid',filter=['journal','year']))
    catalog=dict(modules=dict(literature=dict(datasets=tables)))
    spec=dict(dataset='literature.papers',keys=['pmid'],compare='literature.curated',filters=dict(year='2025'),rule='trim-v1')
    r=structured_counts(catalog,spec,tmp_path)
    assert (r['shared'],r['left_only'],r['right_only'])==(1,1,1)
    assert r['results'][0]['missing']==1 and r['results'][0]['duplicates']==1
    spec.update(compare=None,keys=['pmid','year'],filters=dict(year='2025',journal='A'),denominator='table')
    r=structured_counts(catalog,spec,tmp_path)['results'][0]
    assert (r['valid_pct'],r['selected'],r['distinct'])==(40,3,1)
    with pytest.raises(ValueError):
        structured_counts(catalog,dict(spec,keys=['bogus']),tmp_path)


def test_auto_review_does_not_override_baseline(tmp_path):
    import sqlite3
    sys.path.insert(0,str(ROOT/'src/tools/virus_primer'))
    from artifact_review import review
    path=tmp_path/'workspace.db'
    with sqlite3.connect(path) as db:
        db.execute('create table agent_artifacts(id text,snapshot text,deleted integer)')
        db.execute('insert into agent_artifacts values(?,?,0)',('id',json.dumps({'literature.papers':'v1'})))
        for stamp,state in [('v1:20:20:0','current'),('v2:21:21:0','changed'),(None,'unavailable')]:
            db.commit()
            assert review(path,lambda k:stamp)==1
            assert db.execute('select state from artifact_reviews').fetchone()[0]==state
        assert 'v1' in db.execute('select snapshot from agent_artifacts').fetchone()[0]


def test_visual_evidence_exact_query_and_display(names):
    from agent_runtime.agent_loop import _build_display
    calls=[]
    class API:
        def get_json(self,path,params):
            calls.append((path,params))
            return {'meta':{'page':2,'pages':4,'total':20},'data':[{'photo_id':'img1','caption':'Photo','secret':1}]}
    reg=ToolRegistry();register_reference(reg,API(),{'tools':[{'id':'demo'}]},names)
    text,bad=reg.call('pvdp_visual_evidence',dict(kind='photos',name='番茄斑萎病毒',page=2))
    assert not bad and calls==[('gallery/photos',dict(virus_ictv='Orthotospovirus tomatomaculae',page=2,page_size=6))]
    view=_build_display('pvdp_visual_evidence',text)
    assert view['page']==2 and view['pages']==4 and view['rows'][0]['caption']=='Photo'
    assert 'secret' not in view['rows'][0]
    assert reg.call('pvdp_visual_evidence',dict(kind='photos',name='abc'))[1] and len(calls)==1
    assert not reg.call('pvdp_visual_evidence',dict(kind='symptoms',name='TSWV'))[1]
    assert calls[-1][1]['virus']=='TSWV'


@pytest.mark.parametrize('q,ds,key',[
    ('为什么病毒名称映射表中的记录数量不能直接代表植物病毒物种数量？请结合真实数据说明。','reference.names','ICTV_Name'),
    ('请检查文献表的 PMID 完整率、重复记录数量及实际使用的统计分母，并明确区分题录数和独立研究数。','literature.papers','pmid')])
def test_count_routing(monkeypatch,q,ds,key):
    from agent_runtime import pvdp_reference as ref
    from agent_runtime.agent_loop import AgentLoop
    assert ref.count_intent(q)==ds and not ref.count_intent('2020年'+q)
    assert not ref.count_intent('只统计上述子集'+q)
    class API:
        def get_json(self,path):return {}
    c=dict(dataset=ds,rows=80,distinct=68,duplicates=11,missing=1,key=key,denominator=80)
    monkeypatch.setattr(ref,'dictionary',lambda catalog,name:dict(meta=dict(full_counts=c),data=[]))
    reg=ToolRegistry();register_reference(reg,API(),{'tools':[{'id':'demo'}]})
    out=AgentLoop(reg,lambda *args:pytest.fail('unnecessary LLM')).run(q)
    assert out['answer_mode']=='verified_counts' and out['tool_calls']==1 and '80' in out['answer']
    other=AgentLoop(reg,lambda *a:dict(content='restricted'),allowed_tools=[]).run(q)
    assert other['answer']=='restricted' and not other['steps']
    for mismatch in (dict(key='wrong'),dict(distinct=100),dict(consistent=False),dict(denominator=12)):
        assert not ref.count_summary(ds,json.dumps(dict(data=dict(meta=dict(full_counts=dict(c,**mismatch))))))


def test_duplicate_calls_and_empty_response():
    from agent_runtime.agent_loop import AgentLoop
    reg=ToolRegistry();register_reference(reg,None,{'tools':[{'id':'demo','outputs':[{'file':'report.json','kind':'json'}]}]})
    def llm(messages,tools):
        if not tools:return dict(content='')
        return dict(content='',tool_calls=[dict(id='t'+str(len(messages)),type='function',function=dict(name='pvdp_output_guide',arguments='{"tool":"demo"}'))])
    out=AgentLoop(reg,llm).run('查一下文件说明')
    assert out['tool_calls']==1 and out['answer'] and out['stopped']=='final'
    assert not out.get('step_limit_reached')
    assert AgentLoop(reg,lambda *a:dict(content='  ')).run('问题')['answer']


@pytest.mark.parametrize('text,compare',[
    ('请比较2022年 literature.papers 与 literature.curated 的文献数量，按照 PMID 去重，计算两表交集、各自独有数量以及精选文献占比。',True),
    ('统计2022年 literature.papers 中 relevant 等于0的记录，按 journal 和 year 复合键去重，说明记录数、不同组合数及统计分母。',False)])
def test_annual_stats_guard_and_summary(text,compare):
    from agent_runtime.pvdp_reference import count_intent,count_summary
    spec=count_intent(text)
    assert spec['filters']['year']=='2022' and spec['denominator']=='selected'
    for other in ('仅限某期刊','不包括缺失标题','再查2023年','筛选第一作者'):
        assert count_intent(text+other) is None
    row=dict(dataset='literature.papers',selected=10,table=50,denominator=10,missing=1,valid=9,distinct=8,duplicates=1,cache_version='v2')
    meta=dict(recipe=dict(spec,rule='trim-v1'));rows=[row]
    if compare:
        rows.append(dict(row,dataset='literature.curated'))
        meta.update(shared=2,left_only=6,right_only=6)
    else:assert spec['filters']['relevant']=='0'
    def summary():return count_summary(spec,json.dumps(dict(data=dict(meta=meta,data=rows))))
    assert ('25.00%' if compare else '8 种组合') in summary()
    row['denominator']=50
    assert not summary()
