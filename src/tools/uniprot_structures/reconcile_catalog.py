"""Publish both structure views from one catalog of release metadata.

Input: an immutable export of the previous public Atlas and library JSON,
its scope list, raw identifier list and the checked static-file inventory.
Outputs are written to a staging directory, never to the source release.
No coordinates, predictors or biological data processing are used here.
"""
import argparse
import csv
import hashlib
import json
import os
import re
import tempfile
from collections import Counter, defaultdict
from pathlib import Path


def check(ok, why):
    if not ok:
        raise ValueError(why)


def norm(value):
    return re.sub('[^a-z0-9]', '', value.lower())


def file_key(url):
    name = re.sub(r'\.(?:cif|pdb)(?:\.gz)?$', '', Path(url).name, flags=re.I)
    if '__' in name:
        name = name.rsplit('__', 1)[-1].removesuffix('_model')
    return norm(name)


def read(path):
    return json.loads(path.read_bytes())


def tsv(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream, delimiter='\t'))


def put(path, obj, pretty=False):
    path.parent.mkdir(exist_ok=True, parents=True)
    payload = json.dumps(obj, ensure_ascii=False, allow_nan=False,
                         indent=2 if pretty else None, separators=None if pretty else (',', ':'))
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as fh:
        fh.write(payload.encode())
    os.replace(fh.name, path)


def inventory(atlas, library, raw, controls):
    """Collect file names and sizes only, from the two public static roots."""
    rows = read(atlas / 'webapp/data/proteins.json')
    previous = read(library / 'data/structures_best.json')
    urls = {p['url'] for sp in previous['species'] for p in sp['proteins']}
    for url in urls:
        check(url.startswith(('structures_best_newu/', 'structures_selffold/')) and '..' not in url, 'unexpected static path')
    assets = {}
    for path in (library / 'structures_best_newu').iterdir():
        if path.suffix not in ('.pdb', '.cif') or not path.is_file():
            continue
        ident = file_key(path.name)
        check(ident not in assets, 'ambiguous filename stem')
        assets[ident] = (path.name, path.stat().st_size)
    for url in urls:
        file = (atlas if url.startswith('structures_selffold/') else library) / url
        check(file.is_file() and file.stat().st_size, 'dangling model link: '+url)
    present = {file_key(u) for u in urls}
    extras = []
    for row in rows:
        ident = norm(row['a'])
        if not row['s'] or ident in present:
            continue
        item = assets.get(ident)
        if not item and row['sf']:
            file = atlas / 'structures_selffold' / row['sf']
            item = (file.name, file.stat().st_size if file.is_file() else 0)
        extras.append((ident, *(item or (None, 0))))
    digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    return dict(extra=extras, allPaths=len(urls), bad=0, index=digest(raw),
                scope=digest(controls), previous=digest(library/'data/structures_best.json'))


def reconcile(source, out, release):
    check(source.resolve() != out.resolve(), 'Use an independent staging directory')
    master = read(source/'proteins.json')
    stats = read(source/'stats.json')
    previous = read(source/'structures_best.json')
    cache = read(source/'structures_best_plddt.json')['plddt']
    files = read(source/'inventory.json')
    for field, path in [('index','structures_index.tsv'), ('scope','nonplant_species.tsv'), ('previous','structures_best.json')]:
        check(files[field] == hashlib.sha256((source/path).read_bytes()).hexdigest(), 'snapshot mismatch: '+path)
    for name, digest in files.get('inputs', {}).items():
        check(hashlib.sha256((source/name).read_bytes()).hexdigest() == digest, 'release mismatch: '+name)
    raw = tsv(source/'structures_index.tsv')
    ids = {norm(p['accession']): p for p in raw}
    check(len(ids) == len(raw), 'identifier collision')
    excluded = {r['ictv_name'].strip().casefold() for r in tsv(source/'nonplant_species.tsv')}
    omit = {r['genome'] for r in stats['excluded_records']}
    allowed = {r['accession'] for r in raw if r['accession'].split('_prot_')[0] not in omit
               and r['organism'].strip().casefold() not in excluded}
    check(len(master) == len(allowed) and {r['a'] for r in master} == allowed,
          'scope changed; review the release list before publishing')
    records = defaultdict(list)
    species_meta = {}
    for sp in previous['species']:
        species_meta[sp['name']] = {k:v for k,v in sp.items() if k not in ('proteins','count')}
        for p in sp['proteins']:
            key = file_key(p['url'])
            check(key in ids, 'unknown identifier '+key)
            records[key].append((sp['name'],p))
    check(files['bad'] == 0 and len(records) == files['allPaths'], 'inventory mismatch')
    extras = {k:(f,n) for k,f,n in files['extra']}
    audit = Counter()
    quarantine = []
    for k, group in records.items():
        check(len({p['url'] for _,p in group}) == 1, 'conflicting URLs')
        audit['duplicates'] += len(group)-1
        if ids[k]['accession'] not in allowed:
            quarantine.append(dict(id=ids[k]['accession'],name=ids[k]['organism'],reason='outside release scope',rows=len(group)))
            audit['outside'] += 1
    for p in master:
        key = norm(p['a'])
        check(ids[key]['organism'] == p['o'], 'species mismatch')
        group = records.get(key, [])
        if not p['s']:
            check(not group, 'unreviewed inventory change')
            continue
        if group:
            # A complete identifier and a short accession often describe the
            # same URL. Keep one record and its non-null display metadata.
            check(any(name == p['o'] for name,_ in group), 'species assignment requires review')
            best = max((v for _,v in group), key=lambda v:v.get('plddt') is not None)
            row = dict(best)
            for _, other in group:
                for field in ('host','product','plddt'):
                    if row.get(field) in (None, '') and other.get(field) not in (None, ''):
                        row[field] = other[field]
            row['name_aliases'] = sorted({name for name,_ in group if name != p['o']} | set(row.get('name_aliases', [])))
            audit['cross_name'] += bool(row['name_aliases'])
        else:
            name, size = extras[key]
            if not name:
                check(not any(p.get(k) for k in ('rv','sf','es','a3','hm','p','af')), 'missing file reference')
                quarantine.append(dict(id=p['a'],name=p['o'],reason='source label only',labels=p['s']))
                p['review'] = 'file_unverified'
                p['s'] = []
                audit['unverified'] += 1
                continue
            check(size>0 and name==Path(name).name and file_key(name)==key, 'invalid attachment')
            is_self = name == p.get('sf')
            # Preserve only already published attachments, never synthesize a link.
            fmt = Path(name.removesuffix('.gz')).suffix[1:]
            src = 'SELF' if is_self else {'cif':'AF3','pdb':'RVPSD'}[fmt]
            check(src in p['s'], 'source conflict')
            folder = 'structures_selffold' if is_self else 'structures_best_newu'
            row = dict(fas=name,product=p['e'],src=src,url=folder+'/'+name,fmt=fmt,
                       host='',plen=int(p['L']),full=None,coverage=None,n_variants=0,variants=[],
                       plddt=float(p['pl']) if p['pl'] and re.fullmatch(r'\d+(?:\.\d+)?',p['pl']) else None)
            audit['restored_'+folder] += 1
        check(row['src'] in p['s'], 'metadata not in atlas')
        acc = p['a'].split('_prot_')[-1].rsplit('_',1)[0]
        if not re.fullmatch(r'[A-Z]+_?\d+\.\d+',acc):
            acc = p['a']
        check(all(v.get('acc') in ('',None,acc,p['a']) for _,v in group), 'unrecognized accession')
        row['acc'] = acc
        row['atlas_id'] = p['a']
        p['model'] = row
        # The original ID and the short form remain resolvable in both views.
    publish(master, stats, species_meta, cache, out, release, files)
    put(out/'audit.json',dict(counts=audit,held=quarantine),True)


def publish(master, stats, meta, cache, out, release, files):
    groups = defaultdict(list)
    by_src, combos, selected = Counter(), Counter(), Counter()
    urls, scores, bad_scores = set(), {}, []
    cache_review = Counter()
    for p in master:
        groups[p['o']].append(p)
        by_src.update(p['s'])
        combos[' + '.join('同源' if x == 'HOMOLOGY' else x for x in p['s']) or '无可用模型'] += 1
        model = p.get('model')
        check(bool(model) == bool(p['s']), 'coverage mismatch')
        if not model:
            continue
        check(model['url'] not in urls, 'duplicate asset')
        urls.add(model['url'])
        selected[model['src']] += 1
        # Scores are display metadata. Never substitute one from a different model.
        score = model.get('plddt')
        if score is not None and not 0 <= score <= 100:
            bad_scores.append(model['atlas_id'])
            model['plddt'] = None
        # The old accession-only B-factor cache does not identify a file.
        # Do not treat it as an independent source of confidence values.
        score = model.get('plddt')
        legacy = cache.get(model['acc'])
        if legacy is not None:
            if not 0 <= legacy <= 100:
                cache_review['out_of_range'] += 1
            elif score is None:
                cache_review['no_file_level_score'] += 1
            elif legacy != score:
                cache_review['conflict_with_embedded'] += 1
        if score is not None:
            check(not p['pl'] or float(p['pl']) == score, 'conflicting embedded scores')
            p['pl'] = str(score)
            scores[model['acc']] = score
    coverage, library = [], []
    full = zero = 0
    for species in sorted(groups, key=str.casefold):
        rows = groups[species]
        src = Counter(x for p in rows for x in p['s'])
        models = [p.pop('model') for p in rows if 'model' in p]
        n, m = len(rows), len(models)
        pct = round(m*100/n, 1)
        full += n == m
        zero += not m
        coverage.append(dict(organism=species, n_proteins=n, n_pdb=0, n_afdb=0, n_bfvd_only=0,
                             n_rvpsd=src['RVPSD'], n_af3=src['AF3'], n_esm=src['ESM'], n_self=src['SELF'],
                             n_homology=src['HOMOLOGY'], n_own_structure=m, n_any=m, n_none=n-m,
                             own_pct=pct, any_pct=pct))
        if m:
            info = meta.get(species, {'name':species,'family':'','abbrev':''})
            library.append(dict(info, proteins=models, count=m))
    n, m = len(master), len(urls)
    review = sum(p.get('review') == 'file_unverified' for p in master)
    pct = round(100*m/n, 1)
    pending = {k:v for k,v in stats['pending'].items() if k != 'File unverified'}
    check(sum(pending.values()) == n-m-review, 'review unresolved counts')
    if review:
        pending['File unverified'] = review
    stats.update(built=release, release=release, proteins=n, species=len(groups), own=m, any=m,
                 none=n-m, unverified=review, own_pct=pct, any_pct=pct, by_src=by_src,
                 combos=dict(combos.most_common()), species_full_own=full,
                 species_partial_own=len(library)-full, species_zero_own=zero,
                 species_any=len(library), pending=pending, selected=selected,
                 coverage_basis='One available library file per distinct Atlas protein ID. Source labels may overlap.')
    stats['pipeline_notes'].update({'覆盖判定':'按完整蛋白编号去重，每条须有可用的结构库文件。来源标签可重叠。',
                                    '缺口':f'{n-m:,} 条暂无可用文件，其中 {review} 条待核实。'})
    totals = {k:stats[k] for k in ('proteins','species','own','species_any','none','own_pct','unverified')}
    catalog = dict(generated=release, release=release, atlas=totals, count_species=len(library),
                   count_proteins=m, count_models=m, selected=selected, species=library,
                   rule='One available file per covered Atlas protein; one representative genome per species.',
                   selection='Existing library entries, deduplicated by Atlas ID and file path, plus verified omissions.')
    check(sum(row['n_any'] for row in coverage) == sum(s['count'] for s in library) == m,
          'per-species totals inconsistent')
    check(len(library)+zero == len(groups) and len(library)>=full, 'species mismatch')
    put(out/'stats.json', stats, True)
    put(out/'proteins.json', master)
    put(out/'virus_coverage.json', coverage)
    put(out/'structures_best.json', catalog)
    put(out/'structures_best_plddt.json', dict(generated=release,source='structures_best.json',
        rule='Only scores attached to the published library file. Missing means not reported.', count_proteins=m,
        count_keys=len(scores), count_scored=len(scores),plddt=scores))
    put(out/'check.json',dict(totals=totals, selected=selected, invalid_scores=bad_scores, legacy_cache=cache_review,
        scope_sha256=files['scope'], index_sha256=files['index']),True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('out', type=Path)
    parser.add_argument('--release', required=True)
    args = parser.parse_args()
    reconcile(args.source, args.out, args.release)
