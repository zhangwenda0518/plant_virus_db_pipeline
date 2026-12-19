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



def test_frozen_literature_reader_and_public_shell():
    # Pin the entire historical reader, including its original line endings.
    # Only the two site icons and a CSP-hashed, offline autofill guard differ.
    import base64
    frozen = (READY / 'literature-check.html').read_bytes()
    assert hashlib.sha256(frozen).hexdigest() in {
        'c020e500fb1f2847242fbaca734a8c99a3512c342a8495b808843fd4e865feb3',  # Git LF
        '8b0e2025102fd001d52382ac652db4c99a0859c107748e05fb3e09bc1e4276f2',  # Windows CRLF
    }
    original_icon, = (line for line in frozen.splitlines() if line.startswith(b'<link rel="icon" href="data:'))
    icons = (b'<link rel="icon" type="image/svg+xml" href="/favicon.svg">'
             b'<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png?v=08d1">')
    guard = (b"document.getElementById('search').addEventListener('focus',"
             b"function(){this.readOnly=false;},{once:true});")
    digest = base64.b64encode(hashlib.sha256(guard).digest())
    expected = frozen.replace(original_icon, b'', 1).replace(b'</head>', icons + b'</head>', 1)
    expected = expected.replace(b'script-src ', b"script-src 'sha256-" + digest + b"' ", 1)
    search = b'<input type="search" id="search"'
    expected = expected.replace(search, search + b' readonly', 1)
    expected = expected.replace(b'</body>', b'<script>' + guard + b'</script></body>', 1)
    assert (DOCS / 'help/literature-check.html').read_bytes() == expected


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


def test_described_submission_metadata_not_an_optional_contact():
    source=text(ROOT/'src/db_builder/ncbi_submission/templates/index.html')
    doc=Soup(Template(source).render(recent=[],u=lambda *args,**kwargs:'#'),'html.parser')
    fields=doc.select('input[type=email][name=submitter_email]')
    assert len(fields)==len({f['id'] for f in fields})==4
    for field in fields:
        assert field.has_attr('required')
        assert doc.find('label',attrs={'for':field['id']})
        info=doc.find(id=field['aria-describedby'])
        assert info and 'not a sign-in' in info['data-i18n'] and '提交材料' in info['data-i18n']
    for f in ('tools/evolution/index.html','tools/evolution/app/index.html','analyze/index.html','examples/index.html'):
        assert not page(f).select('input[type=email][required]'), f


def test_both_languages_private_and_expiry():
    s=page('privacy.html')
    assert s.find(id='retention')
    assert 'pvdb_guest' in s.get_text() and 'pvdb_sso' in s.get_text()
    for name in ('tools/evolution/index.html','tools/evolution/app/index.html','analyze/index.html','privacy.html','terms.html','help/implementation.html'):
        src=text(DOCS/name)
        assert not re.search(r'guest (jobs are|results remain) public|访客任务公开|访客结果仍公开|未登录提交的结果默认公开|all tools keep results|analyze job ids are random capability',src,re.I),name
    assert 'package' in page('terms.html').get_text().lower()
    assert 'Hosted MCP' in page('help/agent-privacy.html').get_text()


def test_frozen_package_and_next_release_are_separate():
    sys.path.insert(0,str(ROOT/'scripts'))
    import public_clients as clients
    data=clients.read_local(DOCS)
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


def test_external_archive_directory_only_supplies_pinned_bytes(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/'scripts'))
    import public_clients as clients
    site = tmp_path / 'site'
    (site / 'help').mkdir(parents=True)
    (site / clients.PATHS[0]).write_bytes(b'checked-out docs')
    archives = tmp_path / 'archives'
    archives.mkdir()
    monkeypatch.setenv('PVDP_CLIENT_ARCHIVE_DIR', str(archives))
    entries = []
    for key in clients.PATHS[1:]:
        payload = key.encode()
        entries.append(dict(path='/'+key, size_bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest()))
    (site / clients.RECEIPT).write_text(json.dumps(dict(files=entries)), encoding='utf8')
    with pytest.raises(ValueError, match='missing.*missing'):
        clients.read_local(site)
    for key in clients.PATHS[1:]:
        (archives / Path(key).name).write_bytes(key.encode())
    data = clients.read_local(site)
    assert data[clients.PATHS[0]] == b'checked-out docs'
    assert all(data[k] == k.encode() for k in clients.PATHS[1:])
    (archives / Path(key).name).write_bytes(b'x' * len(key))
    with pytest.raises(ValueError, match='SHA-256'):
        clients.read_local(site)
