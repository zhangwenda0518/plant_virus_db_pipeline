"""Reconcile published display metadata, without reading any sequence or coordinate files.

Read a frozen release (previous Atlas, library, reference index export and
checked web assets). Never write back into the input or infer missing segments.
"""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
import re
from reconcile_catalog import check, put, read


LABELS = {'Modeller':'HOMOLOGY', 'ESMFold2':'ESM', 'AF3':'AF3', 'VAD':'VAD', 'RVPSD':'RVPSD'}


def rebuild(source, dest, release):
    check(source.resolve() != dest.resolve(), 'Use a staging folder')
    data = read(source/'metadata.json')
    atlas = read(source/'proteins.json')
    catalog = read(source/'structures_best.json')
    stats0 = read(source/'stats.json')
    checked = read(source/'checked.json')
    inventory = read(source/'listing.json')[0]
    refs = {r[0]: r for r in data['reference']}
    check(len(refs)==len(data['reference']), 'Repeated reference accession')
    excluded = {s.strip().casefold() for s, in data['excluded']}
    omit = {item['genome'] for item in stats0['excluded_records']}
    eligible = {g for g,r in refs.items() if g not in omit and r[4]!='0' and r[5]!='nonplant'
                and r[1].strip().casefold() not in excluded}
    annotations = {(g,k):n for g,k,n,_ in data['annotations'] if g in eligible and k}
    old_models = {p['atlas_id']:p for group in catalog['species'] for p in group['proteins']}
    check(len(old_models)==catalog['count_proteins'], 'Duplicate baseline IDs')
    by_id = {}
    audit = Counter()
    held = []
    for row in atlas:
        g = row.get('ref') or row['a'].split('_prot_')[0]
        if g not in eligible:
            held.append([row['a'], row['o'], 'outside current reference' if g not in refs else 'excluded'])
            continue
        suffix = row['a'].split('_prot_')[-1]
        key = row.get('pid') or (suffix.rsplit('_',1)[0] if '_' in suffix else row['a'])
        check(key not in by_id, 'Conflicting prior IDs')
        row.update(ref=g, pid=key)
        by_id[key] = row
    ids = set(by_id)
    ref_pid = {}
    for g,k,product in data['cds']:
        if g not in eligible:
            audit['annotation_outside_ref' if g not in refs else 'annotation_excluded'] += 1
            continue
        if not k:
            audit['annotation_no_id'] += 1
            continue
        check(re.fullmatch(r'[A-Z]+_?[0-9]+[.][0-9]+',k), 'Unrecognized protein accession')
        check(k not in ref_pid or ref_pid[k]==g, 'Cross-reference collision')
        ref_pid[k]=g
        if k in by_id:
            check(by_id[k]['ref']==g, 'Reference reassignment requires review')
            audit['already_indexed'] += 1
            continue
        # Use a real accession, never fabricate the suffix of an old GenBank identifier.
        n = annotations.get((g,k))
        by_id[k] = dict(a=k, pid=k, ref=g, o=refs[g][1], e=product or '', L=n or '', s=[],
                        rv='',p='',af='',sf='',es='',hm='',a3='',pl='',bf='')
        audit['added_proteins'] += 1
    check(all(k in by_id and by_id[k]['ref']==g for g,k in annotations), 'Unaccounted reference metadata')
    # Link existing files only when the versioned accession matches. For old
    # ordinal keys require both reference and protein IDs in the same path.
    links = defaultdict(list)
    for url,(source_name,acc,length,size) in inventory.items():
        if not acc or not size or source_name not in LABELS:
            continue
        key = acc if acc in by_id else acc.rsplit('_',1)[0]
        if key not in by_id:
            continue
        row = by_id[key]
        if '_prot_' in url:
            tag = row['ref']+'_prot_'+key+'_'
            if not Path(url).name.startswith(tag) or (acc!=key and row['ref']+'_prot_'+acc not in url):
                continue
        elif acc!=key:
            continue
        src = LABELS[source_name]
        if row.get('L') and length and int(row['L'])!=int(length):
            audit['asset_length_conflicts'] += 1
            continue
        links[key].append((src,url,length,size))
    meta = {s['name']:{k:s.get(k,'') for k in ('name','family','abbrev')} for s in catalog['species']}
    groups = defaultdict(list)
    urls, scores = set(), {}
    selected, sources, combinations = Counter(), Counter(), Counter()
    for k,row in by_id.items():
        g = row['ref']
        ref = refs[g]
        name = ref[1].strip()
        segment = (ref[2] or ref[3]).strip()
        row['segment'] = '' if segment.casefold() in ('unknown','na','n/a','-') else segment
        original_name = row['o']
        row['o'] = name
        groups[name].append(row)
        model = old_models.get(row['a'])
        if original_name!=name:
            audit['relabeled_proteins'] += 1
            row['previous_name'] = original_name
            if model:
                model['name_aliases'] = sorted(set(model.get('name_aliases',[]))|{original_name})
        if not model:
            for src,url,n,size in sorted(links[k],key=lambda t:t[1]):
                response = checked.get(url)
                check(response, 'Unchecked asset '+url)
                if response[0]!=200 or 'html' in (response[1] or '') or int(response[2] or 0)!=size:
                    audit['asset_unavailable'] += 1
                    continue
                if src not in row['s']:
                    row['s'].append(src)
                if model:
                    continue
                row.pop('review',None)
                if not row['L'] and n:
                    row['L']=str(n)
                model = dict(acc=k, atlas_id=row['a'], product=row['e'], fas=Path(url).name, url=url,
                             fmt=Path(url).suffix[1:], src=src, plen=int(row['L']) if row['L'] else None,
                             coverage=None, full=None, plddt=None, host='', n_variants=0,variants=[])
                audit['restored_existing' if k in ids else 'models_on_new_records'] += 1
            if links[k] and not model:
                row['review']='file_unverified'
        check(bool(row['s'])==bool(model), 'Missing attachment')
        if model:
            check(model['url'] not in urls and model['acc']==k and model['src'] in row['s'], 'Asset collision')
            urls.add(model['url'])
            model['segment']=row['segment']
            selected[model['src']]+=1
            if model['plddt'] is not None:
                scores[k]=model['plddt']
            row['_model']=model
        sources.update(row['s'])
        combinations[' + '.join(row['s']) or 'No verified file']+=1
    # Use only the existing ref-to-profile crosswalk as search evidence.
    # A linked profile is never counted as a second species or a second model.
    profile_index = read(source/'profile-links.json')
    references = defaultdict(set)
    for item in by_id.values():
        references[item['ref']].add(item['o'])
    linked = defaultdict(list)
    for label, accessions in profile_index.items():
        if label in groups:
            continue
        matches = {name for g in accessions for name in references.get(g, ())}
        if len(matches)==1:
            linked[next(iter(matches))].append(label)
    profile_lookup = {k:v for v,keys in linked.items() for k in keys}
    unresolved = sorted(set(profile_index)-set(groups)-set(profile_lookup))
    audit['profile_links'] = len(profile_lookup)
    audit['profiles_without_match'] = len(unresolved)
    audit['profiles'] = len(profile_index)
    coverage, library, master = [], [], []
    for name in sorted(groups,key=str.casefold):
        group = sorted(groups[name],key=lambda r:(r['segment'],r['ref'],r['pid']))
        master.extend(group)
        src = Counter(x for p in group for x in p['s'])
        assets = [p.pop('_model') for p in group if '_model' in p]
        n, m = len(group),len(assets)
        pct = round(100*m/n,1)
        labels = sorted({p['segment'] for p in group if p['segment']})
        coverage.append(dict(organism=name,n_proteins=n,n_pdb=0,n_afdb=0,n_bfvd_only=0,
            n_rvpsd=src['RVPSD'],n_af3=src['AF3'],n_esm=src['ESM'],n_self=src['SELF'],
            n_homology=src['HOMOLOGY'],n_vad=src['VAD'],n_own_structure=m,n_any=m,n_none=n-m,
            own_pct=pct,any_pct=pct,segments=labels,n_segments=len(labels),profile_links=sorted(linked[name])))
        if assets:
            library.append(dict(meta.get(name,dict(name=name,family='',abbrev='')),proteins=assets,count=m,profile_links=sorted(linked[name])))
    n, m = len(master),len(urls)
    full = sum(not v['n_none'] for v in coverage)
    pending = sum(r.get('review')=='file_unverified' for r in master)
    check(len({r['a'] for r in master})==n and sum(selected.values())==m, 'Inconsistent counts')
    totals = dict(proteins=n,species=len(coverage),own=m,species_any=len(library),none=n-m,
                  own_pct=round(m*100/n,1),unverified=pending)
    audit['named_segments']=sum(x['n_segments'] for x in coverage)
    audit['segments_in_reference']=len({(refs[g][1], (refs[g][2] or refs[g][3]).strip()) for g in eligible
        if (refs[g][2] or refs[g][3]).strip().casefold() not in ('','unknown','na','n/a','-')})
    audit.update(held=len(held),scope_records=len(eligible),ref_records=len(refs),
                 ref_labels=len({r[1] for r in refs.values()}),
                 indexed_refs=len({r['ref']for r in master}),
                 multi_label=sum(v['n_segments']>1 for v in coverage),
                 original_species=len({r['o']for r in read(source/'proteins.json')}),
                 prior_proteins=len(atlas),prior_available=len(old_models),
                 distinct_annotation_ids=len(ref_pid))
    stats = dict(totals,release=release,built=release,profile_lookup=profile_lookup,unmatched_profiles=unresolved,scope='Reference protein records across all annotated segments',
                 index='proteins.json',index_rows=n,reviewed=0,any=m,any_pct=totals['own_pct'],
                 by_src=sources,selected=selected,combos=dict(combinations.most_common()),
                 species_full_own=full,species_partial_own=len(library)-full,
                 species_zero_own=len(coverage)-len(library),audit=audit,
                 pending={'No verified attachment':n-m-pending,'File unverified':pending},
                 coverage_basis='Count distinct indexed protein accessions, not all virus profiles.',
                 pipeline_notes={'Reference records':len(refs),'Reference labels':audit['ref_labels'],
                                 'References with indexed proteins':audit['indexed_refs'],
                                 'Labels with multiple recorded segments':audit['multi_label']})
    catalog = dict(generated=release,release=release,atlas=totals,count_species=len(library),
                   count_proteins=m,count_models=m,selected=selected,unmatched_profiles=unresolved,species=library,
                   rule='One verified file per covered protein across all annotated reference segments.',
                   selection='Preserve verified links. Add only exact accession matches with a checked public file.')
    put(dest/'stats.json',stats,True)
    put(dest/'proteins.json',master)
    put(dest/'virus_coverage.json',coverage)
    put(dest/'structures_best.json',catalog)
    put(dest/'structures_best_plddt.json',dict(generated=release,source='structures_best.json',count_proteins=m,
        count_keys=len(scores),count_scored=len(scores),plddt=scores,rule='Only published file-level scores.'))
    put(dest/'held.json',held,True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('dest',type=Path)
    parser.add_argument('--release',required=True)
    args=parser.parse_args()
    rebuild(args.source,args.dest,args.release)
