"""Bind versioned editorial figures to the web page and the stats passthrough.
Only reads aggregate receipts. Does not approve an edition or change legacy stats.
"""
from pathlib import Path
import hashlib, html, json, re

START='<!-- pvdb:edition:start -->'
END='<!-- pvdb:edition:end -->'
FIELDS={
    'reference_records':('Parent headers','Ref','headers'),
    'taxids':('Distinct parent TaxIDs','Ref','taxids'),
    'parent_species_labels':('Distinct parent labels (not official species)','Ref','species_labels'),
    'nr_records':('Non-redundant headers','Ref.nr','headers'),
    'representative_records':('Representative headers','Ref.species_rep','headers'),
    'archive_headers':('Full archive headers','Full','headers'),
    'archive_rows':('Full metadata rows','Full','rows'),
}

def _data_dir(docs):
    # A fresh checkout has no local web-server junction at site/data.
    if docs.parts[-3:] == ('src', 'web', 'site'):
        return docs.parents[2] / 'data' / 'site'
    return docs / 'data'

def make_contract(docs,edition):
    folder=docs/'release'/edition
    raw=(folder/'manifest.json').read_bytes()
    m=json.loads(raw)
    stamp=(_data_dir(docs)/'DATA_VERSION').read_bytes()
    d=dict(row.split('=',1) for row in stamp.decode('utf8').splitlines() if '=' in row and not row.startswith('#'))
    if not (d.get('CANDIDATE_EDITION')==m['edition']==edition and d['VERSION']==m['previous_pipeline_stamp']
            and hashlib.sha256(stamp).hexdigest()==m['files']['DATA_VERSION']['sha256']):
        raise ValueError('Version stamp or edition does not match the frozen manifest.')
    digest=hashlib.sha256(raw).hexdigest()
    sums=dict(line.split()[::-1] for line in (folder/'SHA256SUMS.txt').read_text(encoding='utf8').splitlines())
    if sums.get('manifest.json')!=digest:raise ValueError('Receipt digest mismatch')
    platform=json.loads((_data_dir(docs)/'platform_stats.json').read_bytes())
    fields={k:{'definition':title,'value':m['tables'][layer][unit]} for k,(title,layer,unit) in FIELDS.items()}
    for key in ('reference_records','taxids'):
        if fields[key]['value']!=platform['stats'][key]:raise ValueError('Platform headline drift: '+key)
    fields['full_sequences']={'definition':'Indexed entries (not all metadata rows)','value':platform['stats']['full_sequences']}
    fields['evidence_entries']={'definition':'Evidence index entries (not verified claims)','value':m['evidence']['entries']}
    if any(type(v['value']) is not int or v['value']<0 for v in fields.values()):raise ValueError('Invalid count')
    return dict(schema='pvdb.inventory.v1',edition=edition,scope=m['scope'],pipeline_stamp=d['VERSION'],
        statistics_generated=platform['generated'],manifest_sha256=digest,
        status='HOLD' if m['exclusions'] or 'HOLD' in d.get('CANDIDATE_STATUS','') else 'REVIEW',
        exclusions=m['exclusions'],fields=fields)


def fragment(c):
    def esc(v):return html.escape(str(v),quote=True)
    out=[START,'<section id="edition-contract" class="note" data-edition="%s" data-status="%s" data-manifest="%s">'%(
        esc(c['edition']),esc(c['status']),esc(c['manifest_sha256'])),
        '<h2>Which figures can I cite?</h2>',
        f'<p><b>{esc(c["status"])} · {esc(c["edition"])}</b> · Candidate counts, not a final release. The prior pipeline stamp ({esc(c["pipeline_stamp"])}) and index timestamp ({esc(c["statistics_generated"])}) are not release dates for this inventory.</p>',
        '<p>Compare the edition and SHA-256 before quoting a figure. The <a href="/api/v1/stats/platform">API</a> and <code>pvdb://stats/platform</code> use <code>inventory.fields</code>. A response without this edition is not comparable. The legacy <code>stats.species</code> is not a count of parent labels.</p>',
        '<details><summary>Field definitions and file checks</summary><div class="wide" tabindex="0"><table><thead><tr><th>Field</th><th>Definition</th><th>Count</th></tr></thead><tbody>']
    for key,item in c['fields'].items():
        out.append(f'<tr data-field="{esc(key)}"><th scope="row"><code>{esc(key)}</code></th><td>{esc(item["definition"])}</td><td>{item["value"]:,}</td></tr>')
    out+=['</tbody></table></div>','<p style="overflow-wrap:anywhere">Manifest SHA-256: <code>'+esc(c['manifest_sha256'])+'</code></p>',
        '<ul>'+''.join('<li>'+esc(issue)+'</li>' for issue in c['exclusions'])+'</ul></details></section>',END]
    return '\n'.join(out)


def check(docs,edition):
    try:
        c=make_contract(docs,edition)
        obj=json.loads((_data_dir(docs)/'platform_stats.json').read_bytes())
        page=(docs/'numbers.html').read_text(encoding='utf8')
        failures=[]
        if obj.get('inventory')!=c:failures.append('Stats inventory missing or stale; regenerate the editorial metadata')
        if page.count(START)!=1 or page.count(END)!=1 or fragment(c) not in page:
            failures.append('Numbers page inventory missing or stale')
        return failures
    except (ValueError,KeyError,OSError,TypeError) as exc:return ['Channel check: '+str(exc)]


def write(docs,edition,atomic):
    c=make_contract(docs,edition)
    stats=_data_dir(docs)/'platform_stats.json';page=docs/'numbers.html'
    obj=json.loads(stats.read_bytes());obj['inventory']=c
    content=page.read_text(encoding='utf8')
    if content.count(START)==content.count(END)==1:
        a,b=content.split(START);_,end=b.split(END);content=a+fragment(c)+end
    elif START not in content and END not in content and content.count('<p class="receipt">')==1:
        content=content.replace('<p class="receipt">',fragment(c)+'\n<p class="receipt">')
    else:raise ValueError('Unexpected edition markup; no files written')
    for path,s in [(stats,json.dumps(obj,ensure_ascii=False,separators=(',',':'))+'\n'),(page,content)]:
        if path.read_text(encoding='utf8')!=s:atomic(path,s)

if __name__=='__main__':
    import argparse
    from publication_check import DOCS,EDITION,atomic
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument('--write',action='store_true')
    if cli.parse_args().write:write(DOCS,EDITION,atomic)
    errors=check(DOCS,EDITION)
    if errors:raise SystemExit('; '.join(errors))
    print('Editorial metadata matches locally:',EDITION,'(not release approval)')
