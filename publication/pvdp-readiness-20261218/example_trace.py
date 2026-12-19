"""Read only the public example's archive metadata. No sequence, service, or user inputs.

Default: verify the included aggregate. --workspace compares the aggregate to the
specific dated, published local example. No network calls and no source URLs emitted.
"""
import hashlib, json, argparse, string
from pathlib import Path
from collections import Counter

HERE=Path(__file__).resolve().parent


def require(cond,what):
    if not cond:raise ValueError(what)


def digest(raw):return hashlib.sha256(raw).hexdigest()


def occurrences(o):
    if isinstance(o,list):
        for elem in o:yield from occurrences(elem)
    elif isinstance(o,dict):
        for k,v in o.items():
            if k=='source_url' and isinstance(v,str) and v.strip():yield v
            if isinstance(v,(list,dict)):yield from occurrences(v)


def encode(items):
    order={}
    for item in items:
        if item not in order:order[item]=len(order)
        require(order[item]<26,'Use a new layout for a larger example.')
        yield string.ascii_uppercase[order[item]]


def workspace(receipt):
    base=HERE.parents[1]/'src/web/site/examples'
    keys=['manifest.json','output/end_to_end/manifest.json']
    main,out=[(base/p).read_bytes() for p in keys]
    for key,raw,rec in zip(keys,(main,out),receipt['manifests'],strict=True):
        require(rec['name']==key and digest(raw)==rec['local_sha256'],'File list changed: '+key)
    files,inner=map(json.loads,(main,out))
    pref='output/end_to_end/'
    for key in ('engine_version','generated_at','data_version'):
        require(files[key]==inner[key]==receipt[key],'Different provenance: '+key)
    projected={k[len(pref):]:v for k,v in files['files'].items() if k.startswith(pref)}
    require(projected==inner['files'],'Output descriptions do not match.')
    require(len(projected)==receipt['common_outputs'],'Output count changed.')
    require(sum(v['bytes'] for v in projected.values())==receipt['shared_output_bytes'],'Byte count changed.')
    require(sum(v['bytes'] for v in files['files'].values())==receipt['all_listed_bytes'],'Overall byte count changed.')
    raw=(base/'output/end_to_end/blocks.json').read_bytes()
    require(digest(raw)==projected['blocks.json']['sha256'],'Not the same saved example.')
    return {'key':'source_url','rule':'Non-blank string values in JSON traversal order; equality of exact strings, no URL or document normalization.',
            'file_sha256':digest(raw),'symbols':list(encode(occurrences(json.loads(raw))))}


def check(record,with_files=False):
    main,inner=record['manifests']
    require(all(r['status']==200 and r['local_sha256']==r['remote_sha256'] and r['same_bytes'] for r in (main,inner)),
            'The two website lists must each match the corresponding local file.')
    require(main['declared']==record['extra_inputs_in_main']+inner['declared'],'Scope mismatch.')
    require(inner['declared']==record['common_outputs']==record['matches_by_size']==record['matches_by_sha256'],
            'Shared file declarations differ.')
    require(record['input_bytes']+record['shared_output_bytes']==record['all_listed_bytes'],'Byte counts differ.')
    trace=record['trace'];symbols=trace['symbols']
    require(trace['key']=='source_url' and list(encode(symbols))==symbols,'Reference labels out of order.')
    require(len(symbols)==7 and sorted(Counter(symbols).values())==[1,1,1,1,1,2],'Different saved example.')
    head=json.loads((HERE/'link-recheck.json').read_bytes())['example']['assets']
    require(next(x['local_sha256'] for x in head if x['relative']=='output/end_to_end/blocks.json')==trace['file_sha256'],'Mismatch with the public document review.')
    if with_files:require(trace==workspace(record),'Reference pattern changed.')
    return record


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace',action='store_true')
    args=parser.parse_args()
    data=check(json.loads((HERE/'example-trace.json').read_bytes()),args.workspace)
    labels=data['trace']['symbols']
    print('PASS: output manifest',data['common_outputs'],'shared entries;',len(labels),'non-empty fields;',len(set(labels)),'distinct strings.')
    print('Checked against workspace.' if args.workspace else 'Internal record only; original files not included in the review kit.')

