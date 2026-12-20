"""Offline Chromium checks for conversation-scoped result cards."""
from pathlib import Path
from zipfile import ZipFile

import pytest

pw = pytest.importorskip('playwright.sync_api')
SITE = Path(__file__).resolve().parents[1] / 'src/web/site'


def test_result_workbench():
    with pw.sync_playwright() as runtime:
        exe = runtime.chromium.executable_path
        if not Path(exe).is_file():
            pytest.skip('Playwright Chromium not installed')
        browser = runtime.chromium.launch(executable_path=exe)
        page = browser.new_page(viewport={'width': 375, 'height': 780})
        page.set_default_timeout(4500)
        errors = []
        page.on('pageerror', lambda err: errors.append(str(err)))

        def serve(route):
            if route.request.url == 'https://test.invalid/':
                route.fulfill(content_type='text/html', body='<div id="messages" class="ag-messages"></div>'
                              '<div id="attachment-queue"></div><button id="btn-send"></button>')
            elif route.request.url.split('/')[-1] in ('echarts.min.js', 'xlsx.full.min.js'):
                route.fulfill(path=SITE / 'lib' / route.request.url.split('/')[-1])
            else:
                route.abort()

        page.route('**/*', serve)
        page.goto('https://test.invalid/')
        page.add_style_tag(path=SITE / 'agent/agent.css')
        js = (SITE / 'agent/agent.js').read_text(encoding='utf8').split('  if (document.readyState')[0]
        page.evaluate(js + '''
          window.desk=showResearchDesk;
          window.run=()=>{
            state.projectId='p';state.conversationId='c';window.calls=[];
            window.saved=()=>artifactStore('p','list').then(ds=>ds.map(d=>[d.ext,d.blob.size,d.source]));
            window.other=()=>artifactStore('q','list');
            window.prompt=()=> 'test';
            window.fetch=async (path,init)=>{
              calls.push(init.method);
              if(init.method==='POST')window.tsv=await init.body.get('file').text();
              return {ok:true,json:async()=>({ok:true,files:[{id:'test'}]})};
            };
            appendMessage('user','report',{attachments:[{id:'original',filename:'first.csv'}]});
            appendMessage('assistant','<think>omitted PMID:123</think>Answer PMID:456',{presentation:[{
              type:'table',dataset:'Papers',tool:'pubmed_search',total:50,columns:['year','count','title','pmid'],
              rows:Array.from({length:25},(_,i)=>({year:2000+i,count:25-i,title:'paper '+i,pmid:'456'}))
            }]});
          };
        })();''')
        page.evaluate('run()')
        assert '1/1' in page.inner_text('.ag-evidence summary')
        page.evaluate('desk()')
        assert 'omitted' not in page.inner_text('dialog')
        page.get_by_text('Reuse', exact=True).click()
        page.locator('.ag-attach-rm').click()
        assert page.evaluate('calls') == []
        page.locator('.ag-preview summary').click()
        assert page.locator('tbody tr').count() == 10
        page.locator('th button').nth(1).click()
        assert page.locator('tbody td').nth(1).inner_text() == '1'
        page.locator('.ag-work-view input').fill('paper 1')
        assert '11 rows' in page.inner_text('.ag-work-view')
        page.get_by_text('›', exact=True).click()
        assert page.locator('tbody tr').count() == 1
        assert page.evaluate('messages.scrollWidth===messages.clientWidth')
        with page.expect_download() as download:
            page.get_by_text('Excel', exact=True).click()
        with ZipFile(download.value.path()) as book:
            assert b'A1:D12' in book.read('xl/worksheets/sheet1.xml')
            assert b'Papers' in book.read('xl/worksheets/sheet2.xml')
        with page.expect_download() as download:
            page.get_by_text('CSV', exact=True).click()
        assert len(download.value.path().read_text(encoding='utf-8-sig').splitlines()) == 12
        page.get_by_text('Save to project · md',exact=True).click()
        page.get_by_text('Save to project · tsv',exact=True).click()
        page.get_by_text('Chart', exact=True).click()
        page.get_by_text('Save to project · png',exact=True).click()
        page.wait_for_function('async () => (await saved()).length === 3')
        saved = page.evaluate('saved()')
        assert sorted(i[0] for i in saved)==['md','png','tsv']
        assert all(i[1]>0 and 'Papers' in i[2] for i in saved)
        assert page.evaluate('other()') == []
        for label in ('SVG', 'PNG ×3'):
            with page.expect_download() as download:
                page.get_by_text(label, exact=True).click()
            assert download.value.path().stat().st_size > 1000
        page.get_by_text('Close', exact=True).click()
        page.get_by_text('Attach to next turn', exact=True).click()
        page.wait_for_function('!!window.tsv')
        rows = page.evaluate('tsv').splitlines()
        assert len(rows) == 12 and all(len(r.split('\t')) == 5 for r in rows)
        assert not errors
        browser.close()


def test_pvdp_guide():
    with pw.sync_playwright() as runtime:
        exe = runtime.chromium.executable_path
        if not Path(exe).is_file():
            pytest.skip('Playwright Chromium not installed')
        b = runtime.chromium.launch(executable_path=exe)
        page = b.new_page(viewport={'width':375,'height':760})
        page.set_default_timeout(3000)
        errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        payloads = {'/api/v1/':{'modules':{'test':{'label':'Demo','datasets':[
                        {'endpoint':'/api/v1/test/names','columns':['Name'],'pk':'Name','description':'Demo'}]}}},
                    '/api/v1/stats/dashboard':{'generated_at':'v1','full':{'kpis':{'sequences':30},'sequenceTypes':[['a',20],['b',10]]},
                                               'ref':{'kpis':{'sequences':2},'sequenceTypes':[['b',2]]}} ,
                    '/data/analysis_tools.json':{'tools':[{'name':'Demo','id':'demo','outputs':[
                        {'file':'report.tsv','kind':'tsv','description':'Report metadata'}]}]}}

        def serve(route):
            path=route.request.url.split('test.invalid')[-1].split('?')[0]
            if path=='/api/agent/projects/p/artifacts':
                return route.fulfill(json={'files':[dict(id='file',name='note.md',version=1,ext='md',source='manual',size=5,created='2026')]})
            if path=='/api/agent/projects/p/artifacts/file':
                return route.fulfill(json={'content':'SGVsbG8='})
            if path=='/api/agent/counts/test.names':
                return route.fulfill(json={'ok':True,'analysis':{'recipe':route.request.post_data_json,'results':[dict(dataset='test.names',cache_version='v1',table=12,selected=12,valid=12,distinct=3,duplicates=9,missing=0,denominator=12,valid_pct=100)],'rule':'Demo'}})
            if path=='/agent/field-notes.json':
                return route.fulfill(json={'fields':{'name':'测试释义'}})
            if path=='/api/agent/conversations/old':
                return route.fulfill(json={'conversation':{'project_id':'p','id':'old','messages':[
                    {'role':'assistant','content':'<think>private</think>Saved answer'}]}})
            if path in payloads:
                route.fulfill(json=payloads[path])
            else:
                route.fulfill(content_type='text/html',body='<textarea id="composer"></textarea>')

        page.route('**/*',serve)
        page.goto('https://test.invalid/agent/',referer='https://test.invalid/viruspage/?name=TSWV&token=private')
        page.add_style_tag(path=SITE/'agent/agent.css')
        js=(SITE/'agent/agent.js').read_text(encoding='utf8').split('  if (document.readyState')[0]
        page.evaluate(js+'''window.guide=openPvdpGuide;
        window.reportTest=()=>{
          state.meta={authenticated:true};state.projectId='p';state.projects=[{id:'p',title:'Demo'}];
          var dlg=workDialog('Cloud');cloudLibrary(dlg,'p',uiText);dlg.querySelector('details').open=true;
        };
        window.claim=(text)=>reviewClaims(document.body,text,[{rows:[{pmid:456,abstract:'The data are consistent.'}]}]);
        window.auditKeys=()=>selectionAudit('literature.papers',['pmid'],[['A'],['A'],['B'],['']],true,uiText);
        window.audit=(claim)=>reviewCounts(document.body,claim,[{dataset:'stats.dashboard.ref.sequenceTypes',reference:{record_count:2,group_sum:2,generated_at:'v1'}}]);window.historyTest=function(){state.projectId="p";state.conversations=[{id:"old",project_id:"p",title:"Previous"},{id:"bad",project_id:"other"}];projectHistory(workDialog("Test"));};window.ref=pvdpPage();})();''')
        assert page.evaluate('ref') == {'label':'Virus profile · TSWV','path':'/viruspage/'}
        page.evaluate('guide()')
        page.get_by_role('cell',name='Name',exact=True).wait_for()
        page.get_by_text('测试释义').wait_for()
        page.get_by_text('Structured statistics · reproducible').click()
        page.get_by_text('Calculate',exact=True).click()
        with page.expect_download() as result:
            page.get_by_text('Download recipe').click()
        assert 'PVDP-RECIPE/1' in result.value.path().read_text(encoding='utf8')
        page.get_by_text('Tool outputs',exact=True).click()
        page.locator('.ag-guide-body summary').click()
        page.get_by_text('Report metadata',exact=True).wait_for()
        page.get_by_text('Platform charts',exact=True).click()
        page.get_by_text('Records: 30',exact=False).first.wait_for()
        page.locator('.ag-guide-body select').first.select_option('1')
        assert 'Group subtotal: 2' in page.inner_text('.ag-guide-body')
        page.get_by_text('Ask about this',exact=True).click()
        assert 'stats.dashboard.ref.sequenceTypes' in page.input_value('#composer')
        page.evaluate('historyTest()')
        page.get_by_text('Previous answers in this project').click()
        assert page.locator('dialog[open] option').count()==2
        page.locator('dialog[open] select').select_option('old')
        page.get_by_text('Saved answer',exact=True).first.click()
        page.get_by_text('Quote in draft').click()
        draft=page.input_value('#composer')
        assert 'Saved answer' in draft and 'private' not in draft
        page.evaluate('audit("总记录数：4")')
        page.locator('details.ag-evidence summary').last.click()
        page.get_by_text('Stated count conflicts', exact=False).first.wait_for()
        page.evaluate('audit("分组合计：2")')
        page.locator('details.ag-evidence summary').last.click()
        page.get_by_text('Stated count matches', exact=False).first.wait_for()
        assert '3/4' in page.evaluate('auditKeys()') and 'Repeated: 1' in page.evaluate('auditKeys()')
        for phrase,label in [('The data are consistent','Supported ·'),('The data are not consistent','Not supported'),('A different scientific statement','Insufficient evidence')]:
            page.evaluate('s=>claim(s+" (PMID:456)")',phrase)
            assert label in page.locator('details.ag-evidence').last.text_content()
        page.evaluate('reportTest()')
        page.get_by_role('checkbox',name='note.md v1').check()
        with page.expect_download() as result:
            page.get_by_text('HTML report',exact=True).click()
        assert 'Hello' in result.value.path().read_text(encoding='utf8')

        assert not errors
        b.close()


def test_page_handoff_all_routes():
    import re
    nav=(SITE/'lib/site-nav.js').read_text(encoding='utf8').split('// Public-page handoff only:')[1]
    js=nav[nav.index('(function()'):]
    agent=(SITE/'agent/agent.js').read_text(encoding='utf8').split('var routes={')[1].split('};')[0]
    paths=set(re.findall("'(/[^']+)':",agent))
    assert paths==set(re.findall("'(/[^']+)':",js))
    with pw.sync_playwright() as runtime:
        if not Path(runtime.chromium.executable_path).is_file():
            pytest.skip('Playwright Chromium not installed')
        b=runtime.chromium.launch()
        page=b.new_page()
        page.route('**/*',lambda route:route.fulfill(content_type='text/html',body='<a href="/agent/" onclick="return false">Agent</a><select id="rstatus"><option value="q">Review</option></select><main><table><thead><tr><th>Name</th></tr></thead><tbody><tr><td>PRIVATE</td></tr></tbody></table></main>'))
        page.goto('https://test.invalid/regulatory/')
        page.evaluate(js)
        for path in paths:
            ctx=page.evaluate("""path=>{history.replaceState(null,'',path+'?token=PRIVATE&year=2024');document.querySelector('a').click();return JSON.parse(sessionStorage.getItem('pvdp:public-view'));}""",path)
            assert ctx['path']==path and 'PRIVATE' not in str(ctx)
            assert 'year=2024' in ctx['filters'] and ctx['tables'][0]['rows']==1
            if path=='/regulatory/':
                assert 'rstatus=Review' in ctx['filters']
        b.close()


def test_scientific_cards_and_local_reports():
    import xml.etree.ElementTree as ET
    with pw.sync_playwright() as runtime:
        exe = runtime.chromium.executable_path
        if not Path(exe).is_file():pytest.skip('Playwright Chromium not installed')
        browser=runtime.chromium.launch(executable_path=exe)
        page=browser.new_page(viewport={'width':375,'height':800})
        page.set_default_timeout(5500)
        errors=[];page.on('pageerror',lambda err:errors.append(str(err)))
        def serve(route):
            name=route.request.url.split('/')[-1]
            if name in ('echarts.min.js','xlsx.full.min.js'):route.fulfill(path=SITE/'lib'/name)
            elif not name:route.fulfill(content_type='text/html',body='<main id="messages"></main>')
            elif name=='test.png':route.fulfill(content_type='image/png',body=__import__('base64').b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='))
            else:route.abort()
        page.route('**/*',serve);page.goto('https://test.invalid/')
        page.add_style_tag(path=SITE/'agent/agent.css')
        js=(SITE/'agent/agent.js').read_text(encoding='utf8').split('  if (document.readyState')[0]
        page.evaluate(js+r'''
          window.closeAll=()=>document.querySelectorAll('dialog').forEach(d=>d.close());
          const box=document.getElementById('messages');
          function table(dataset,row){return {type:'table',dataset,columns:Object.keys(row),rows:[row]};}
          renderPresentation(box,[table('gallery.photos',{thumb:'data/test.png',caption:'Original caption',source:'DPV'}),
            table('literature.papers',{title:'Paper',doi:'10.1000/test',pmid:'1234'}),
            table('symptoms.table',{host_latin:'Sample',symptoms_std:'Observation',evidence_grade:'legacy'}),
            table('literature.papers',{selected:40,distinct:39}),{type:'task',task_id:'demo',status:'running',progress:55}]);
          window.quality=()=>qualityReport({filename:'Demo',quality:[{sheet:'Sheet A',missing:4,missing_columns:[]}]});
          window.testFile=(name,text)=>resultPreview(new File([text],name));
          window.annotate=()=>new Promise(resolve=>document.createElement('canvas').toBlob(b=>{pvImage(new File([b],'photo.png'));resolve();}));
          window.exportDemo=format=>{var a=el('article');a.innerHTML='<h1>研究 &amp; Demo</h1><p>PMID: 123</p><table><tr><th>Key</th></tr><tr><td>=1+1</td></tr></table>';
            var img=el('img');img.src=el('canvas').toDataURL();img.alt='Demo';a.append(img);return projectExport(a,format);};
          window.badURL=citedMedia('https://untrusted.invalid/a.jpg');
        })();''')
        assert not page.evaluate('badURL')
        assert page.locator('.pv-evidence').count()==3 and page.locator('progress').get_attribute('value')=='55'
        assert page.locator('.pv-source-item a[href^="https://pubmed.ncbi.nlm.nih.gov/"]').count()==1
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        page.locator('.pv-zoom').click();page.locator('dialog[open] img').wait_for();page.evaluate('closeAll()')
        page.evaluate('quality()');page.get_by_text('Sheet A').wait_for()
        assert page.locator('dialog[open]').evaluate('d=>d.scrollWidth===d.clientWidth')
        assert page.locator('dialog[open] .ag-scroll').evaluate('s=>s.scrollWidth>s.clientWidth && getComputedStyle(s).overflowX==="auto"')
        page.evaluate('closeAll()')
        page.evaluate('annotate()');page.locator('dialog[open] input').fill('point');page.locator('dialog[open] canvas').click()
        with page.expect_download() as result:page.get_by_text('Download PNG',exact=True).click()
        assert result.value.path().read_bytes().startswith(b'\x89PNG');page.evaluate('closeAll()')
        page.evaluate("testFile('example.nwk','((A:1,B:2),C);')");page.locator('dialog[open] canvas').first.wait_for();page.evaluate('closeAll()')
        page.evaluate(r"testFile('matrix.tsv','id\tX\tY\nA\t1\t2\nB\t3\t4')")
        page.get_by_text('Matrix heatmap',exact=True).click();page.locator('dialog[open] canvas').first.wait_for();page.evaluate('closeAll()')
        for fmt in ('docx','xlsx'):
            with page.expect_download() as result:page.evaluate('fmt=>exportDemo(fmt)',fmt)
            with ZipFile(result.value.path()) as z:
                assert z.testzip() is None
                for filename in z.namelist():
                    if filename.endswith(('.xml','.rels')):ET.fromstring(z.read(filename))
                if fmt=='docx':
                    assert '研究 &amp; Demo' in z.read('word/document.xml').decode() and 'word/media/1.png' in z.namelist()
                else:assert b'<f>' not in z.read('xl/worksheets/sheet2.xml')
        page.evaluate("exportDemo('pdf')");page.locator('dialog.ag-printable').wait_for()
        assert page.pdf().startswith(b'%PDF') and not errors
        browser.close()


def test_output_profiles_and_project_monitor():
    import json
    manifest=json.loads((SITE.parents[2]/'data/site/analysis_tools.json').read_text(encoding='utf8'))
    entries=[t['id']+'/'+o['file'] for t in manifest['tools'] for o in t['outputs']]
    with pw.sync_playwright() as runtime:
        exe=runtime.chromium.executable_path
        if not Path(exe).is_file():pytest.skip('No browser installed')
        browser=runtime.chromium.launch(executable_path=exe)
        page=browser.new_page(viewport={'width':375,'height':780});page.set_default_timeout(3000)
        page.route('**/*',lambda route:route.fulfill(content_type='text/html',body='<main></main>'))
        page.goto('https://test.invalid/');page.add_style_tag(path=SITE/'agent/agent.css')
        js=(SITE/'agent/agent.js').read_text(encoding='utf8').split('  if (document.readyState')[0]
        page.evaluate(js+'''window.profiles=PV_OUTPUTS;
        renderPresentation(document.querySelector('main'),[{tool:'pvdp_output_guide',type:'table',dataset:'output guide · end_to_end',columns:['file','format'],rows:[{file:'manifest.json',format:'json'}]}]);
        window.inspect=(name)=>resultPreview(new File(['{"key":"abc"}'],name),{tool:'end_to_end',file:'manifest.json',kind:'json',columns:['key','version']});
        window.show=()=>{
          state.projectId='p';state.projects=[{id:'p',title:'Demo'}];
          window.fetch=async ()=>({ok:true,json:async()=>({ok:true,enabled:false,now:1,candidates:[{id:1,title:'demo',label:'stat'}],tasks:[{task_id:'task',progress:30,title:'demo',live:true}],reviews:[{id:'1234',state:'done',message:1,title:'demo',updated:1,report:{decision:'conflict',reviews:[{role:'scope',sources:['S1'],reason:'check scope',verdict:'conflict'}]}}]})});
          projectMonitor();
        };})();''')
        profiles=page.evaluate('profiles');assert len(profiles)==len(entries)==66 and sorted(profiles)==sorted(entries)
        assert len(set(p[1] for p in profiles.values()))==66
        assert page.locator('main .pv-source-item summary').inner_text().endswith('manifest.json')
        page.evaluate("inspect('manifest.json')");page.get_by_text('Not seen: version',exact=False).first.wait_for()
        page.keyboard.press('Escape');page.evaluate("inspect('wrong.zip')");page.get_by_text('Different extension.',exact=False).wait_for()
        page.keyboard.press('Escape');page.evaluate('show()');page.locator('dialog[open] summary').click()
        page.get_by_text('check scope',exact=True).wait_for();assert page.locator('progress').get_attribute('value')=='30'
        assert page.locator('dialog[open]').evaluate('d=>d.scrollWidth<=d.clientWidth')
        browser.close()
