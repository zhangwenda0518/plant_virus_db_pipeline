"""Check fixed public page wording and links only. No account, private task or workflow."""
from pathlib import Path
import argparse, json, re
from bs4 import BeautifulSoup
from literature import save, timestamp, digest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ORIGIN = 'https://39.106.101.94'
READER = '/help/literature-check.html'
PAGES = ('/help/', READER, '/help/api.html', '/examples/', '/privacy.html',
         '/terms.html', '/tools/evolution/', '/analyze/', '/ncbisub/')
EDITION = json.loads((HERE/'literature-evidence/literature-receipt.json').read_bytes())['result_sha256']


def local(path):
    if path == '/ncbisub/':
        from jinja2 import Template
        template = (ROOT/'src/db_builder/ncbi_submission/templates/index.html').read_text(encoding='utf-8-sig')
        return Template(template).render(recent=[], u=lambda *args, **kw:'#').encode()
    file = ROOT/'src/web/site'/path[1:]
    return (file/'index.html' if path.endswith('/') else file).read_bytes()


def published(path, observation):
    import requests
    if path not in PAGES:raise ValueError('Only named documents')
    with requests.get(ORIGIN+path, stream=True, timeout=(6,15), allow_redirects=False,
                      headers={'User-Agent':'PVDP-document-review/1.0'}) as response:
        observation['http'] = response.status_code
        if response.status_code != 200:
            return None
        if response.headers.get('Content-Type','').lower().split(';')[0].strip() != 'text/html':
            raise ValueError('Unexpected media type')
        result = bytearray()
        for block in response.iter_content(32768):
            result.extend(block)
            if len(result)>2_000_000:raise ValueError('Unexpected document size')
        return bytes(result)


def assess(blobs):
    seen = {path: BeautifulSoup(body.decode('utf-8-sig'), 'html.parser')
            for path,body in blobs.items() if body}
    empty = BeautifulSoup('', 'html.parser')
    def page(path):return seen.get(path,empty)
    def raw(path):return (blobs.get(path) or b'').decode('utf-8-sig').casefold()
    def visible(path):return ' '.join(page(path).stripped_strings).casefold()
    holds = ['missing page: '+p for p in PAGES if p!=READER and p not in seen]
    notes=[]
    def require(condition, label):
        if not condition:holds.append(label)

    hub = page('/help/')
    require(hub.select_one('#examples a[href="/examples/"]'), 'help: completed example link')
    require(page('/examples/').select_one('#read-example') and
            page('/examples/').select_one('a[href="/examples/manifest.json"]'), 'example: guide or manifest')
    tree=hub.select_one('a.card[href="/relations/hosts/"] .path')
    require(tree and tree.get_text(strip=True)=='/relations/hosts/', 'help: tree card target and label')
    require(not hub.select_one('a[href="/help/review-example.html"]'), 'help: obsolete practice link')
    api = page('/help/api.html')
    markup = ' '.join(node.get('data-i18n-html','') for node in api.select('[data-i18n-html]'))
    old='a[href="/data/"],a[href="/reference/data/"]'
    require(api.select_one('a[href="/download.html"]') and not api.select(old) and
            not BeautifulSoup(markup,'html.parser').select(old),'API help: download or directory link')
    direct = bool(hub.select_one('a[href="'+READER+'"]'))
    panel = hub.select_one('#publication-years a[hidden][data-page="'+READER+'"][data-edition]')
    fallback = bool(panel and panel.get('data-edition')==EDITION and hub.select_one('#publication-years p'))
    live = bool(page(READER).select_one('script#archive[type="application/json"]') and EDITION in raw(READER))
    if direct:require(live,'help: reader linked but missing or wrong edition')
    elif not fallback:holds.append('help: no matching reader entry or inline explanation')
    if fallback and not live:notes.append('Inline date explanation only; no matching reader deployed.')

    evo='/tools/evolution/'
    # Count the affected lines of copy once per element, not once per language.
    legacy_pattern=re.compile(r'guest jobs are public|访客任务公开|未登录提交的结果默认公开',re.I)
    legacy_nodes=set()
    for item in page(evo).select('[data-i18n],[data-i18n-html]'):
        if any(legacy_pattern.search(item.get(k,'')) for k in ('data-i18n','data-i18n-html')):
            legacy_nodes.add(id(item))
    for node in page(evo).find_all(string=legacy_pattern):
        if node.parent.name not in ('style','script'):
            legacy_nodes.add(id(node.parent))
    legacy=len(legacy_nodes)
    require(not legacy, 'Evolution: obsolete public-by-default statement')
    require('new guest and account tasks are private' in visible(evo) and 'no email is required' in visible(evo),
            'Evolution: private tasks and no email')
    require('private by default' in visible('/analyze/') and 'no email or account' in visible('/analyze/'),
            'Analyze: private tasks and no email')
    require('pvdb_guest' in visible('/privacy.html') and 'pvdb_sso' in visible('/privacy.html') and
            'private by default' in visible('/privacy.html'), 'privacy: guest and account session wording')
    require('submission-package form' in visible('/terms.html') and 'do not require an account or email' in visible('/terms.html'),
            'terms: optional preparation form distinct from analysis')
    require(not any(page(p).select('input[type="email"][required]') for p in ('/analyze/',evo,'/examples/')),
            'required email in a core document')
    form = page('/ncbisub/')
    emails = form.select('input[type="email"][name="submitter_email"][required]')
    explained=0
    for elem in emails:
        items=[form.find(id=i) for i in elem.get('aria-describedby','').split()]
        if elem.get('id') and form.find('label',attrs={'for':elem['id']}) and any(
                i and 'not a sign-in' in i.get_text(' ',strip=True).casefold() for i in items):
            explained+=1
    require(len(emails)==explained==4,'submission form: confirm all four labelled contact explanations')
    return {'copy_status':'HOLD' if holds else 'MATCH', 'holds':holds,'notes':notes,
            'reader':{'linked_directly':direct,'inline_fallback':fallback,'matching_edition':live},
            'required_contact_fields':len(emails),'explained_fields':explained,
            'legacy_public_statements':legacy,'runtime':'NOT TESTED','editorial_approval':'NOT ASSESSED'}


def review(public=False):
    report={'scope':'HTML wording and links only. The separate email form requires editorial review.',
            'source':ORIGIN if public else 'local documents and empty form template',
            'start_utc':timestamp(),'pages':{}}
    blobs={}
    for path in PAGES:
        row=report['pages'][path]={'utc':timestamp()}
        try:
            blob=published(path,row) if public else local(path)
            if blob:
                blob.decode('utf-8-sig')
                blobs[path]=blob
                if path!='/ncbisub/':row['sha256']=digest(blob)
        except (OSError, ValueError) as exc:
            row['error']=type(exc).__name__
    report.update(assess(blobs))
    report['end_utc']=timestamp()
    return report


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--public',action='store_true')
    cli.add_argument('--out',type=Path)
    args=cli.parse_args()
    if args.out and args.out.exists():raise FileExistsError('Keep the previous receipt; choose a new name.')
    result=review(args.public)
    if args.out:save(args.out,result)
    print(result['copy_status'],result['source'],'| runtime:',result['runtime'])
    for note in result['holds']+result['notes']:print(' -',note)
    raise SystemExit(1 if result['holds'] else 0)

