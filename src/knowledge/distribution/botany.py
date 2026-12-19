"""Compile observed plant ranges and published habitat descriptors, independently of virus geography."""
import argparse
import csv
import hashlib
import io
import json
import math
import re
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[3]
RAW = ROOT/'data/external/botany'
CACHE = ROOT/'data/site/host_analysis/plant_profiles.json'
URLS = {'wcvp.zip': 'https://sftp.kew.org/pub/data-repositories/WCVP/wcvp.zip',
        'level3.geojson': 'https://raw.githubusercontent.com/tdwg/wgsrpd/master/geojson/level3.geojson'}


def fetch(folder):
    folder.mkdir(exist_ok=True, parents=True)
    for filename, url in URLS.items():
        path = folder/filename
        if path.exists():
            continue
        tmp = folder/(filename+'.part')
        with urlopen(url, timeout=90) as src, tmp.open('wb') as dst:
            while block := src.read(1024*1024):
                dst.write(block)
        if filename.endswith('.zip'):
            with zipfile.ZipFile(tmp) as z:
                if not {'wcvp_names.csv','wcvp_distribution.csv'} <= set(z.namelist()):
                    raise ValueError('Unexpected WCVP archive')
        else:
            if not json.loads(tmp.read_text(encoding='utf8'))['features']:
                raise ValueError('No plant region geometry')
        tmp.replace(path)


def sha(path):
    with path.open('rb') as f:
        digest = hashlib.sha256()
        while block := f.read(1024*1024):
            digest.update(block)
        return digest.hexdigest()


def records(z, filename, fields):
    with io.TextIOWrapper(z.open(filename), encoding='utf-8-sig', newline='') as f:
        reader = csv.reader(f, delimiter='|', quoting=csv.QUOTE_NONE)
        header = next(reader)
        idx = [header.index(k) for k in fields.split()]
        for row in reader:
            if row:
                yield tuple(row[i] for i in idx)


def host_names(data):
    with (data/'host_taxonomy.tsv').open(encoding='utf-8-sig', newline='') as f:
        allowed = {r['Host']:r['Family'] for r in csv.DictReader(f, delimiter='\t')
                   if r['Group']=='Plant' and r['Ambiguous']=='0'}
    with (data/'virus_host_range.tsv').open(encoding='utf-8-sig', newline='') as f:
        labels = {s.strip() for r in csv.DictReader(f, delimiter='\t') for s in r['Host_List'].split(';') if s.strip()}
    # No inference from a genus, a cultivar, or a loose text match.
    eligible = {s:allowed[s] for s in labels if s in allowed and re.fullmatch('[A-Z][a-z-]+ [a-z][a-z-]+',s)}
    return labels, eligible


def resolve(z, eligible):
    candidates = defaultdict(set)
    fields = 'plant_name_id taxon_name taxon_rank taxon_status accepted_plant_name_id family'
    for pid, name, rank, status, target, family in records(z,'wcvp_names.csv',fields):
        if name not in eligible or rank!='Species':
            continue
        if eligible[name] and family != eligible[name]:
            continue
        if status=='Accepted':
            candidates[name].add(pid)
        elif status=='Synonym' and target:
            candidates[name].add(target)
    matched = {s:next(iter(ids)) for s,ids in candidates.items() if len(ids)==1}
    wanted = set(matched.values())
    profiles = {}
    fields = 'plant_name_id taxon_name taxon_rank taxon_status family lifeform_description climate_description ipni_id'
    for pid, name, rank, status, family, form, climate, ipni in records(z,'wcvp_names.csv',fields):
        if pid in wanted and rank=='Species' and status=='Accepted':
            profiles[pid] = dict(name=name, family=family, form=form, biome=climate, ipni=ipni,
                                 native=[], introduced=[], excluded=0)
    matched = {s:pid for s,pid in matched.items() if pid in profiles}
    return matched, profiles, sorted(s for s,ids in candidates.items() if len(ids)>1)


def assign_ranges(profiles, rows, regions):
    audit = Counter()
    pairs = defaultdict(set)
    for pid, code, introduced, extinct, doubtful in rows:
        if pid not in profiles:
            continue
        if code not in regions or introduced not in ('0','1') or extinct!='0' or doubtful!='0':
            profiles[pid]['excluded']+=1
            audit['unmapped' if code not in regions else 'filtered']+=1
            continue
        pairs[pid,code].add(introduced)
    for (pid,code), flags in sorted(pairs.items()):
        if len(flags)!=1:
            profiles[pid]['excluded']+=1
            audit['conflict']+=1
            continue
        field = 'native' if '0' in flags else 'introduced'
        profiles[pid][field].append(code)
        audit[field]+=1
    return audit


def svg_path(geom):
    if geom['type'] not in ('Polygon','MultiPolygon'):
        raise ValueError(geom['type'])
    polys = geom['coordinates'] if geom['type']=='MultiPolygon' else [geom['coordinates']]
    result = []
    for polygon in polys:
        for ring in polygon:
            pts = []
            for lon,lat,*_ in ring:
                x = (max(-180,min(180,lon))+180)*1000/360
                y = 250*(1-math.asinh(math.tan(math.radians(max(-85,min(85,lat)))))/math.pi)
                value = f'{x:.2f} {y:.2f}'
                if not pts or value!=pts[-1]:
                    pts.append(value)
            if len(pts)>=3:
                result.append('M'+'L'.join(pts)+'Z')
    return ''.join(result)


def compile_profiles(folder, data):
    features = json.loads((folder/'level3.geojson').read_text(encoding='utf8'))['features']
    regions = {}
    for feature in features:
        props = feature['properties']
        code = props['LEVEL3_COD']
        label, old = regions.get(code,(props['LEVEL3_NAM'],''))
        regions[code] = [label, old+svg_path(feature['geometry'])]
    labels, eligible = host_names(data)
    with zipfile.ZipFile(folder/'wcvp.zip') as z:
        matched, profiles, ambiguous = resolve(z,eligible)
        audit = assign_ranges(profiles,records(z,'wcvp_distribution.csv',
            'plant_name_id area_code_l3 introduced extinct location_doubtful'),regions)
        version = '-'.join(f'{x:02}' for x in z.getinfo('wcvp_names.csv').date_time[:3])
    if not matched or not audit['native']:
        raise ValueError('No botanical ranges recovered; check input schema')
    audit.update(catalog_labels=len(labels), eligible=len(eligible), matched=len(matched), plants=len(profiles),
                 with_ranges=sum(bool(p['native'] or p['introduced']) for p in profiles.values()),
                 with_biome=sum(bool(p['biome']) for p in profiles.values()), ambiguous=len(ambiguous))
    sources = dict(citation='Govaerts R (ed.). WCVP: World Checklist of Vascular Plants. Royal Botanic Gardens, Kew.',
                   edition=version, doi='https://doi.org/10.34885/egs6-cp24',
                   license='https://creativecommons.org/licenses/by/3.0/', geography='TDWG WGSRPD Level 3',
                   files={k:dict(url=url,sha256=sha(folder/k)) for k,url in URLS.items()},
                   local={k:sha(data/k) for k in ['host_taxonomy.tsv','virus_host_range.tsv']})
    return dict(sources=sources, stats=audit, regions=regions, by_label=matched, plants=profiles,
                ambiguous=ambiguous, unresolved=sorted(set(eligible)-set(matched)))


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--fetch',action='store_true',help='Download missing public plant source files')
    args=ap.parse_args()
    if args.fetch:
        fetch(RAW)
    result=compile_profiles(RAW,CACHE.parent)
    tmp=CACHE.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(result,ensure_ascii=False,separators=(',',':'),sort_keys=True),encoding='utf8')
    tmp.replace(CACHE)
    print(result['stats'])
    print(Counter(p['biome'] for p in result['plants'].values()).most_common(15))


if __name__=='__main__':
    main()
