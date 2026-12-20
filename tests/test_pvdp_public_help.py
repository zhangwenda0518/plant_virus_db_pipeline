"""Static publication contracts: no real data submission, external service, or account."""
import json, re, sys, hashlib
from pathlib import Path
from urllib.parse import urlsplit
import pytest
from bs4 import BeautifulSoup as Soup
from jinja2 import Template

ROOT=Path(__file__).resolve().parents[1]
DOCS=ROOT/'src/web/site'
READY=ROOT/'publication/pvdp-readiness-20261218'


def text(f):return f.read_text(encoding='utf-8-sig')

def page(name):return Soup(text(DOCS/name),'html.parser')


def links(s):
    # Both the fallback markup and either language may generate a link.
    yield from s.select('a[href]')
    for el in s.select('[data-i18n-html]'):
        for part in el['data-i18n-html'].split('|'):
            for a in Soup(part,'html.parser').select('a[href]'):
                yield a


def test_real_example_and_no_broken_preview():
    s=page('help/index.html')
    hrefs={a['href'] for a in s.select('#examples a[href]')}
    assert {'/examples/','/help/qa-study.html','/help/saved-result.html'}<=hrefs
    assert '/help/literature-check.html' not in hrefs
    reader=s.select_one('#examples #publication-years a[hidden][data-page="/help/literature-check.html"]')
    assert reader and not reader.has_attr('href')
    evidence=json.loads((READY/'literature-evidence/literature-receipt.json').read_bytes())
    assert reader['data-edition']==evidence['result_sha256']
    assert evidence['n']==200 and evidence['source_updated_as_written'].startswith('2026-10-16')
    assert reader['data-edition'] in text(DOCS/'help/literature-check.html')
    assert s.select_one('#quickstart a[href="/examples/"]')
    assert not s.select('a[href*="review-example.html"]')
    assert s.select_one('a.admin-only[href="/help/fold.html"]')
    # The general relationships tab and the separately titled tree are distinct pages.
    tree_url='/relations/hosts/'
    tree_links=[a for a in s.select('a[href]') if 'Host Plant Tree' in a.get_text(' ',strip=True)]
    assert len(tree_links)==2 and all(a['href']==tree_url for a in tree_links)
    assert s.select_one('a.card[href="/relations/hosts/"] .path').get_text(strip=True)==tree_url
    assert 'Host Plant Tree' in page('relations/hosts/index.html').title.get_text()
    for href in hrefs:
        url=urlsplit(href)
        if url.path.startswith('/help/') or url.path=='/examples/':
            p=DOCS/url.path.lstrip('/')
            if p.is_dir():p=p/'index.html'
            assert p.is_file(),url.path
        if href.startswith('#'):assert s.find(id=href[1:]) is not None
    public=page('examples/index.html')
    assert public.find(id='read-example') and public.find(id='result')
    assert public.select_one('a[href="/examples/manifest.json"]')
    assert public.select_one('a[href="/help/output-formats.html"]')
    assert 'not independent confirmation' in public.get_text(' ',strip=True)
    assert (DOCS/'help/literature-check.html').read_bytes()==(READY/'literature-check.html').read_bytes()


@pytest.mark.parametrize('name',['help/index.html','help/implementation.html','help/api.html','help/mcp.html','examples/index.html','analyze/index.html','privacy.html','terms.html'])
def test_no_public_admin_links_or_directory_targets(name):
    s=page(name)
    assert len(s.select('link[rel="canonical"]'))==1
    assert len(s.select('meta[property="og:url"]'))<=1
    internal={'/numbers.html','/api/v1','/api/v1/','/dev/','/help/fold.html','/help/onekp.html'}
    for a in links(s):
        url=urlsplit(a['href'])
        if url.netloc or url.scheme:continue
        if url.path in internal:
            assert any('admin-only' in e.get('class',[]) for e in [a,*a.parents]), (name,url.path)
        assert url.path not in ('/data/','/reference/data/','/genes/data/','/help/review-example.html'),(name,url.path)
        if url.fragment and not url.path:assert s.find(id=url.fragment), (name,url.fragment)


def test_submission_email_is_optional_metadata():
    source=text(ROOT/'src/db_builder/ncbi_submission/templates/index.html')
    doc=Soup(Template(source).render(recent=[],u=lambda *args,**kwargs:'#'),'html.parser')
    fields=doc.select('input[type=email][name=submitter_email]')
    assert len(fields)==len({f['id'] for f in fields})==4
    for field in fields:
        assert not field.has_attr('required')
        label=doc.find('label',attrs={'for':field['id']})
        assert label and 'optional' in label.get_text(' ',strip=True).lower()
        assert any('可选' in e.get('data-i18n','') for e in label.select('[data-i18n]'))
        info=doc.find(id=field['aria-describedby'])
        assert info and 'not a sign-in' in info['data-i18n'] and '提交包' in info['data-i18n']
    for f in ('tools/evolution/index.html','tools/evolution/app/index.html','analyze/index.html','examples/index.html'):
        assert not page(f).select('input[type=email][required]'), f


def test_both_languages_private_and_expiry():
    s=page('privacy.html')
    assert s.find(id='retention')
    assert 'pvdb_guest' in s.get_text() and 'pvdb_sso' in s.get_text()
    for name in ('tools/evolution/index.html','tools/evolution/app/index.html','analyze/index.html','privacy.html','terms.html','help/implementation.html'):
        src=text(DOCS/name)
        assert not re.search(r'guest (jobs are|results remain) public|访客任务公开|访客结果仍公开|未登录提交的结果默认公开|all tools keep results|analyze job ids are random capability',src,re.I),name
    for name in ('privacy.html','tools/evolution/app/index.html','analyze/index.html','help/implementation.html'):
        src=text(DOCS/name)
        assert re.search(r'capability link|能力链接',src,re.I),name
        assert not re.search(r'private by default|does not grant access|link alone',src,re.I),name
    assert 'email address' in page('terms.html').get_text().lower()
    assert 'Hosted MCP' in page('help/agent-privacy.html').get_text()


def test_homepage_footer_displays_standard_license():
    s=page('index.html')
    footer=s.select_one('footer.site-foot') or s.select_one('footer')
    assert footer
    text_=' '.join(footer.get_text(' ',strip=True).split())
    assert 'Code: MIT License' in text_
    assert 'Original curated data: CC BY 4.0' in text_
    assert 'Third-party materials retain upstream terms' in text_
    assert footer.select_one('a[href="/license.html"]')


def test_frozen_package_and_next_release_are_separate():
    sys.path.insert(0,str(ROOT/'scripts'))
    import public_clients as clients
    data={k:(DOCS/k).read_bytes() for k in clients.PATHS}
    actual=clients.analyse(data)
    assert actual==json.loads(text(DOCS/clients.RECEIPT))
    for f in actual['files']:
        assert f['sha256']==hashlib.sha256(data[f['path'].lstrip('/')]).hexdigest()
    assert set(clients.compare_worktree(data,actual))<=set(actual['skills'])
    assert 'http://&lt;host&gt;' not in text(DOCS/'help/api.html')
    assert '21-tool build' not in text(DOCS/'help/mcp.html')


def test_declaring_tools_not_permission():
    s=page('help/api.html')
    assert s.find(id='mcp') and s.find(id='skills') and s.find(id='openapi')
    assert 'not a permission grant' in s.get_text()
    assert s.select_one('a[href="/help/client-manifest.json"]')
    assert s.select_one('a[href="/help/mcp.html"]')
