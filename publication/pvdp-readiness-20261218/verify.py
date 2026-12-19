"""Network-free verification for the publication-date example (standard library)."""
from __future__ import annotations
import argparse, csv, hashlib, json, io
from collections import Counter
from pathlib import Path

import literature as lt

ROOT = Path(__file__).resolve().parent
DEFAULT = ROOT/'literature-evidence'


def check(value, label):
    if not value:
        raise ValueError(label)


def read_table(path, expected, sha):
    raw = path.read_bytes()
    check(hashlib.sha256(raw).hexdigest() == sha, 'File digest: ' + path.name)
    rs = csv.DictReader(io.StringIO(raw.decode('utf-8')), delimiter='\t', quoting=csv.QUOTE_NONE)
    check(rs.fieldnames == expected, 'Column names: ' + path.name)
    return list(rs)


def second_read(r):
    # Recalculate from the sampled fields; do not read saved labels as truth.
    def compare(a,b):
        if '' in (r[a],r[b]):
            return 'unavailable'
        return ['different','same'][int(r[a]==r[b])]
    dates = (r['local_year'], r['online_year'], r['print_year'])
    if '' in dates:
        result='incomplete'
    elif len(set(dates))==1:
        result='both'
    elif dates[0] in dates[1:]:
        result=('online_only','print_only')[dates[1:].index(dates[0])]
    else:
        result='neither_same_dates' if dates[1]==dates[2] else 'neither'
    return dict(identity=compare('doi','med_doi'),med_year_relation=compare('local_year','med_year'),
                online_relation=compare('local_year','online_year'),year_interpretation=result)


def verify(folder=DEFAULT, *, catalogue=None):
    folder=Path(folder)
    record=json.loads((folder/'literature-receipt.json').read_bytes())
    check(record['schema']==lt.SCHEMA, 'Schema')
    check(record['protocol_sha256']==lt.digest((ROOT/'Literature-protocol.md').read_bytes()),'Protocol digest')
    check(record['providers']=={'med':lt.PUBLIC,'crossref':lt.REGISTRY}, 'Provider metadata')
    rs=read_table(folder/'literature-sample.tsv',lt.FIELDS,record['tsv_sha256'])
    scored=read_table(folder/'literature-results.tsv',lt.FIELDS+lt.OUTCOME,record['result_sha256'])
    lt.validate(rs)
    n=len(rs)
    check(n==record['n']==len(scored) and 0<n<=record['eligible']<=record['population'], 'Denominator')
    check([r['row'] for r in rs]==[f'L{i:03}' for i in range(1,n+1)],'Row order')
    check(rs==sorted(rs,key=lambda r:(lt.digest((lt.SCHEMA+':'+r['pmid']).encode()),r['pmid'])), 'ID order')
    if catalogue is not None:
        source=lt.sample(Path(catalogue).read_bytes(),n)
        check(all(record[k]==v for k,v in source.items() if k!='rows'), 'Sampling frame changed')
        check(source['rows']==[{k:r[k] for k in lt.FIELDS[:4]} for r in rs], 'Sample selection')
    for r,out in zip(rs,scored):
        check(out=={**r,**second_read(r)}=={**r,**lt.classify(r)},'Classification: '+r['row'])
    summary=record['aggregate']
    check(lt.summarize(scored)==summary,'Summary')
    for key in lt.OUTCOME:
        check(Counter(r[key] for r in scored)==Counter(summary[key]),'Distribution: '+key)
    diff=[r for r in rs if r['local_year'] and r['online_year'] and r['local_year']!=r['online_year']]
    paired=[r for r in rs if r['online_year'] and r['print_year']]
    check(len(diff)==summary['online_relation']['different'],'Online date denominator')
    check(len(paired)==summary['two_dates_present'],'Two dates denominator')
    check(sum(r['online_year']!=r['print_year'] for r in paired)==summary['two_dates_differ'],'Two dates contrast')
    check(sum(r['local_year']==r['print_year'] for r in diff)==summary['online_disagreement_matches_print'],'Print matches')
    return record,rs,scored


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--folder',type=Path,default=DEFAULT)
    p.add_argument('--catalogue',type=Path,help='Optional: exact original catalogue, not the current live website.')
    a=p.parse_args()
    record,rows,_=verify(a.folder,catalogue=a.catalogue)
    print('PASS:',len(rows),'records; metadata digests, labels and counts agree.')
    print('Full sampling frame:', 'matched' if a.catalogue else 'not supplied; selection from the parent catalogue was not tested.')
