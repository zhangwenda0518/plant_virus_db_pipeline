"""Build an offline, country-level evidence atlas from PVDP snapshots. Python 3.10+."""
from __future__ import annotations

import argparse
import csv
import io
import hashlib
import json
import re
import sqlite3
import tempfile
import zipfile
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DATA = ROOT / 'data/site'
SITE = ROOT / 'src/web/site/distribution'
OUT = ROOT / 'data/out/distribution'

# Source-specific labels. Never collapse former countries into current borders.
LABELS = {
    'Vietnam': 'VNM', "Cote d'Ivoire": 'CIV', 'Taiwan': 'TWN', 'East Timor': 'TLS',
    'Virgin Islands (US)': 'VIR', 'Wallis and Futuna Islands': 'WLF', 'Venezuela': 'VEN',
    'Reunion': 'REU', 'Virgin Islands (British)': 'VGB', 'Bolivia': 'BOL',
    'United States of America': 'USA', 'Aland': 'ALA', 'St. Pierre and Miquelon': 'SPM',
    'Moldova': 'MDA', 'Korea': 'KOR', 'Tanzania': 'TZA', 'Falkland Is.': 'FLK',
    'São Tomé and Principe': 'STP', 'Czech Rep.': 'CZE', 'Brunei': 'BRN',
    'N. Mariana Is.': 'MNP', 'U.S. Virgin Is.': 'VIR', 'Russia': 'RUS', 'Turkey': 'TUR',
    'Swaziland': 'SWZ', 'S. Geo. and S. Sandw. Is.': 'SGS', 'Faeroe Is.': 'FRO',
    'Iran': 'IRN', 'Lao PDR': 'LAO', 'Br. Indian Ocean Ter.': 'IOT', 'Fr. Polynesia': 'PYF',
    'Syria': 'SYR', 'Macedonia': 'MKD', 'Bosnia and Herz.': 'BIH', 'Micronesia': 'FSM',
    'W. Sahara': 'ESH', 'Dem. Rep. Congo': 'COD', 'Dominican Rep.': 'DOM',
    'Dem. Rep. Korea': 'PRK', 'Palestine': 'PSE', 'St. Vin. and Gren.': 'VCT',
    'Solomon Is.': 'SLB', 'Cape Verde': 'CPV', 'Saint Helena': 'SHN', 'Cayman Is.': 'CYM',
    'Eq. Guinea': 'GNQ', 'Turks and Caicos Is.': 'TCA', 'Antigua and Barb.': 'ATG',
    'S. Sudan': 'SSD', 'Central African Rep.': 'CAF',
}
MONTHS = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.lower().split()


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', newline='', dir=path.parent, delete=False) as f:
        f.write(text)
    Path(f.name).replace(path)


def key(s):
    return ' '.join(re.sub(r'[^a-z0-9\u4e00-\u9fff]+', ' ', s.casefold()).split())


def year(value):
    """Only unambiguous collection years; a range spanning two years is unknown."""
    parts = (value or '').strip().split('/')
    if len(parts) > 2:
        return 0
    dates = []
    for part in parts:
        m = re.fullmatch(r'(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?', part)
        try:
            if m:
                y, month, day = m.groups()
                dt = date(int(y), int(month or 1), int(day or 1))
            else:
                m = re.fullmatch(r'(?:(\d{1,2})-)?([a-zA-Z]{3})-(\d{4})', part)
                if not m:
                    return 0
                day, month, y = m.groups()
                dt = date(int(y), MONTHS.index(month.lower()) + 1, int(day or 1))
        except ValueError:
            return 0
        if not 1800 <= dt.year <= date.today().year:
            return 0
        dates.append(dt)
    return dates[0].year if dates[0].year == dates[-1].year and dates[0] <= dates[-1] else 0


class Atlas:
    def __init__(self, directory, aliases, names):
        self.countries = names
        self.iso = {**{label: iso for iso, label in names.items()}, **LABELS}
        self.data = {}
        self.lookup = defaultdict(set)
        self.aliases = aliases
        self.audit = Counter()
        self.missing = defaultdict(Counter)
        for item in directory:
            name = item['name']
            self.lookup[key(name)].add(name)
            self.data[name] = dict(aliases=item['aliases'], family=item['family'], url=item['url'],
                                   samples=[], events=[], states=[], runs=[], precision=Counter(),
                                   host_fields=Counter(), host_catalog=None)
        for label, index in aliases['alias'].items():
            if type(index) is int and re.search(r'[\u4e00-\u9fff]', label):
                name = aliases['canon'][index]
                if name in self.data:
                    self.data[name].setdefault('zh', []).append(label)

    def resolve(self, label):
        if label in self.data:
            return label
        norm = key(label)
        hits = self.lookup.get(norm)
        if hits:
            return next(iter(hits)) if len(hits) == 1 else None
        idx = self.aliases['alias'].get(norm)
        if type(idx) is int:
            name = self.aliases['canon'][idx]
            if name in self.data:
                return name
        return None

    def records(self, rows, runs=False, host_years=None):
        field = 'runs' if runs else 'samples'
        seen = {}
        metadata = {}
        for r in rows:
            self.audit[field+'_input'] += 1
            label = (r['Species_ICTV'] or r.get('Species_NCBI') or '').strip()
            name = self.resolve(label)
            if not name:
                self.missing[field][label] += 1
                continue
            acc = r['Run' if runs else 'Accession'].strip()
            if not acc or (runs and not re.fullmatch(r'[SED]RR\d+', acc)):
                self.audit[field+'_invalid_id'] += 1
                continue
            iso = r['Country_ISO3'].strip().upper()
            if iso not in self.countries:
                iso = ''
            identity = (name, acc) if runs else acc
            record = (name, iso, year(r['Collection_Date']))
            if not runs:
                level = r.get('Geo_Level', '')
                if not iso:
                    level = 'unlocated'
                elif level not in ('territory', 'historical'):
                    level = 'subdivision' if level == 'country_subdivision' and (r.get('Country_Subdivision') or '').strip() else 'country'
                host = (r.get('Host') or '').strip().casefold()
                if identity in metadata:
                    old_level, old_host = metadata[identity]
                    if old_level != level:
                        level = 'country' if iso else 'unlocated'
                    if old_host != host:
                        host = ''
                metadata[identity] = (level, host)
            if identity in seen:
                self.audit[field+'_duplicates'] += 1
                if seen[identity] != record:
                    seen[identity] = None  # conflicting metadata: quarantine both, not first-wins
            else:
                seen[identity] = record
        counts = Counter(v for v in seen.values() if v)
        for acc, (level, host) in metadata.items():
            if seen[acc] is None:
                continue
            name, iso, y = seen[acc]
            v = self.data[name]
            v['precision'][level] += 1
            self.audit['geo_'+level] += 1
            if host:
                if host_years is not None:
                    host_years[name][y][' '.join(host.split())] += 1
                v['host_fields']['filled'] += 1
                self.audit['host_filled'] += 1
                if iso and y:
                    v['host_fields']['located_dated'] += 1
                    self.audit['host_located_dated'] += 1
        self.audit[field+'_conflicts'] = sum(v is None for v in seen.values())
        for (name, iso, y), n in sorted(counts.items()):
            self.data[name][field].append([iso, y, n])
            self.audit[field] += n
            if iso:
                self.audit[field+'_located'] += n
            if y:
                self.audit[field+'_dated'] += n
            if iso and y:
                self.audit[field+'_located_dated'] += n

    def host_catalog(self, rows):
        # Aggregate source labels only. A metadata entry is not a confirmed host species.
        labels = defaultdict(list)
        for row in rows:
            name = self.resolve(row['Species'])
            if name:
                labels[name].append(row)
            else:
                self.missing['host_catalog'][row['Species']] += 1
        for name, group in labels.items():
            if len(group) > 1:
                group = [r for r in group if r['Species'] == name]
                if len(group) != 1:
                    self.missing['host_ambiguous'][name] += 1
                    continue
            r = group[0]
            self.data[name]['host_catalog'] = dict(labels=int(r['Num_Hosts']),
                origin=r['Origin'], literature_edges=int(r['Lit_Edge_Count']))
            self.data[name]['host_names'] = sorted({s.strip() for s in r.get('Host_List','').split(';') if s.strip()})
            self.audit['host_catalog_taxa'] += 1
            self.audit['host_literature_taxa'] += int(r['Lit_Edge_Count']) > 0

    def reports(self, rows):
        seen = set()
        for r in rows:
            self.audit['notices_input'] += 1
            if not r['official'] or r['tier'] not in ('official_alert', 'official_report'):
                continue
            if r['event_type'] not in ('first_report', 'outbreak', 'report', 'official_report', 'eradication'):
                continue
            label = r['virus_ictv_name']
            if not label:
                continue
            name = self.resolve(label)
            if not name:
                self.missing['events'][label] += 1
                continue
            eid = r['event_id']
            if not eid or eid in seen:
                continue
            seen.add(eid)
            iso = r['country_iso3'] if r['country_iso3'] in self.countries else ''
            stamp = r['date_published'] or r['date_reported'] or r['date']
            self.data[name]['events'].append(dict(iso=iso, year=year(stamp), date=stamp,
                id=eid, source=r['source_id'], type=r['event_type'], title=r['title'], url=r['source_url']))
            self.audit['events'] += 1
            self.audit['events_located'] += bool(iso)

    def eppo(self, nodes, folder):
        for node in nodes:
            code = node['eppocode']
            path = folder/(code+'.json')
            if not path.exists():
                continue
            tables = (read(path).get('distribution') or {}).get('tables', [])
            if not tables:
                continue
            name = self.resolve(node['title']) if node['level'] == 'Species' else None
            if not name:
                self.missing['eppo_taxon'][code+': '+node['title']] += 1
                continue
            for table in tables:
                if table['headers'] != ['Continent', 'Country', 'State', 'Status']:
                    raise ValueError('Unknown EPPO schema: '+code)
                for _, country, region, status in table['rows']:
                    iso = self.iso.get(country)
                    if iso not in self.countries:
                        self.missing['eppo_country'][country] += 1
                        continue
                    kind = status.split(',')[0]
                    if kind not in ('Present', 'Absent', 'Transient'):
                        self.missing['eppo_status'][status] += 1
                        continue
                    row = [iso, region, status, code]
                    if row not in self.data[name]['states']:
                        self.data[name]['states'].append(row)
                        self.audit['subnational' if region else 'national_'+kind] += 1

    def climate(self, qpd, taxa):
        matches = {t['qpd_name'].casefold(): t for t in taxa if t['qpd_plant_scope']=='plant_virus'}
        for label, series in qpd['series'].items():
            t = matches[label.casefold()]
            target = t['local_canonical'] if t['local_match'] != 'none' else label
            name = self.resolve(target)
            if not name or 'climate' in self.data[name]:
                raise ValueError('Review QPD match for '+label)
            flags = []
            if any(s['threshold'] <= 0 for s in series.values()):
                flags.append('zero_threshold')
            if any(s['tss'] is not None and not -1 <= s['tss'] <= 1 for s in series.values()):
                flags.append('tss_range')
            if len({s['threshold'] for s in series.values()}) != 1:
                flags.append('variable_threshold')
            self.data[name]['climate'] = dict(name=label, series=series, flags=flags)
            self.audit['qpd_periods'] += len(series)
            for flag in flags:
                self.audit[flag] += 1

    def finish(self, paths, qpd, has_runs):
        outlines = [[self.iso.get(label, ''), path] for label, path in paths.items()]
        codes = {iso for iso, _ in outlines if iso}
        for field in ('samples', 'events', 'states', 'runs', 'climate'):
            self.audit['taxa_'+field] = sum(bool(v.get(field)) for v in self.data.values())
        pairs = defaultdict(set)
        for name, v in self.data.items():
            for iso, _, _ in v['samples']:
                if iso:
                    pairs[name, iso].add('sample')
            for e in v['events']:
                if e['iso']:
                    pairs[name, e['iso']].add('report')
            for iso, region, status, _ in v['states']:
                if not region:
                    pairs[name, iso].add(status.split(',')[0])
            for iso, _, _ in v['runs']:
                if iso:
                    pairs[name, iso].add('run')
        self.audit.update(taxa=len(self.data), taxa_geographic=len({n for n,i in pairs}),
            jurisdictions=len({i for n,i in pairs}), country_pairs=len(pairs),
            additional_pairs=sum('sample' not in v and bool(v-{'run'}) for v in pairs.values()),
            additional_present=sum('sample' not in v and 'Present' in v for v in pairs.values()),
            additional_transient=sum('sample' not in v and 'Transient' in v for v in pairs.values()),
            additional_absent=sum('sample' not in v and 'Absent' in v for v in pairs.values()),
            additional_report_only=sum(v-{'run'} == {'report'} for v in pairs.values()),
            sample_absent_overlap=sum({'sample','Absent'} <= v for v in pairs.values()))
        return dict(schema=2, stats=self.audit, countries=self.countries, outlines=outlines,
                    table_only=sorted({i for n,i in pairs} - codes), has_runs=has_runs,
                    qpd={k:v for k,v in qpd.items() if k!='series'}, taxa=self.data)


def load_tsv(atlas, path, runs=False):
    with path.open(encoding='utf-8-sig', newline='') as f:
        records = csv.DictReader(f, delimiter='\t', quoting=csv.QUOTE_NONE)
        required = {'Species_ICTV','Country_ISO3','Collection_Date','Run' if runs else 'Accession'}
        if not required.issubset(records.fieldnames):
            raise ValueError('Missing columns: '+str(required-set(records.fieldnames)))
        atlas.records(records, runs)


def load_sra(atlas, db, crosswalk):
    """Read the species-level plant subset used by sra_app; never use candidate/triple summaries."""
    by_id = defaultdict(set)
    with crosswalk.open(encoding='utf-8-sig', newline='') as f:
        for row in csv.DictReader(f, delimiter='\t'):
            for taxid in row['NCBI_Taxids'].split(';'):
                if taxid.strip():
                    by_id[taxid.strip()].add(row['Species_ICTV'])

    def detections(conn):
        sql = """SELECT rm.acc, rv.tax_id, vt.name, rm.country, rm.theyear
                 FROM run_virus rv JOIN run_meta rm ON rv.acc=rm.acc
                 JOIN virus_tax vt ON vt.tax_id=rv.tax_id
                 WHERE rm.side='plant' AND rv.spots>=10
                 AND vt.name<>coalesce(vt.family,'') AND vt.name<>coalesce(vt.genus,'')"""
        for acc, taxid, label, country, stamp in conn.execute(sql):
            hit = by_id.get(str(taxid), set())
            if len(hit) > 1:
                atlas.missing['sra_ambiguous_taxid'][str(taxid)] += 1
                continue
            place = (country or '').split(':')[0].strip()
            yield dict(Run=acc, Species_ICTV=next(iter(hit),label), Collection_Date=str(stamp or ''),
                       Country_ISO3=atlas.iso.get(place, place))

    with closing(sqlite3.connect(db.resolve().as_uri()+'?mode=ro', uri=True)) as conn:
        atlas.records(detections(conn), runs=True)


def coverage(taxa):
    for name, v in taxa.items():
        sampled = {i for i,y,n in v['samples'] if i}
        reports = {e['iso'] for e in v['events'] if e['iso']}
        states = {i:s.split(',')[0] for i,r,s,c in v['states'] if not r}
        extra = (set(states) | reports) - sampled
        overlap = sorted(i for i in sampled if states.get(i)=='Absent')
        counts = Counter(states.values())
        yield [name, sum(n for i,y,n in v['samples']), sum(n for i,y,n in v['samples'] if i and y),
               len(sampled), len(v['events']), len(reports), counts['Present'], counts['Transient'],
               counts['Absent'], len(extra), ';'.join(overlap), len(v.get('climate',{}).get('series',{})),
               ';'.join(v.get('climate',{}).get('flags',[]))]


def attach_plants(result, profiles):
    """Join by reviewed species labels only; never infer a virus location from a plant range."""
    plants = profiles['plants']
    linked = set()
    profiles['biomes'] = Counter(p['biome'] or 'unknown' for p in plants.values())
    for v in result['taxa'].values():
        names = v.pop('host_names', [])
        ids = {profiles['by_label'][s] for s in names if s in profiles['by_label']}
        v['plant_ids'] = sorted(ids, key=lambda pid:plants[pid]['name'])
        v['unmapped_labels'] = [s for s in names if s not in profiles['by_label']]
        linked.update(ids)
    result['botany'] = profiles
    result['stats']['taxa_with_plant_map'] = sum(bool(v['plant_ids']) for v in result['taxa'].values())
    result['stats']['linked_plants'] = len(linked)
    result['schema'] = 3


def export_tables(result, out):
    """One row per evidence unit. No Cartesian product across sources."""
    taxa = result['taxa']
    dest = out/'evidence.zip'
    with zipfile.ZipFile(dest.with_suffix('.tmp'), 'w', compression=zipfile.ZIP_DEFLATED) as z:
        def put(name, header, rows):
            f = io.StringIO(newline='')
            w = csv.writer(f, delimiter='\t', lineterminator='\n')
            w.writerow(header.split())
            w.writerows(rows)
            z.writestr(name+'.tsv', f.getvalue().encode('utf-8-sig'))
            if name in ('coverage','metadata_quality','plant_habitat','habitat_summary','plant_response'):
                write(out/(name+'.tsv'), '\ufeff'+f.getvalue())

        put('coverage', 'taxon accessions located_dated sampling_areas notices notice_areas '
            'eppo_present eppo_transient eppo_absent extra_areas sample_absent_iso3 qpd_periods qpd_flags',
            coverage(taxa))
        levels = ('country','subdivision','territory','historical','unlocated')
        put('metadata_quality', 'taxon '+' '.join(levels)+
            ' host_filled host_located_dated host_labels literature_edges host_origin',
            ((k, *(v['precision'][level] for level in levels), v['host_fields']['filled'],
              v['host_fields']['located_dated'], *((v['host_catalog'] or {}).get(field,'')
              for field in ('labels','literature_edges','origin'))) for k,v in taxa.items()))
        for source, field in [('samples','accessions'), ('runs','runs')]:
            if source=='runs' and not result['has_runs']:
                continue
            put(source, 'taxon iso3 year '+field,
                ((k, iso, y or '', count) for k,v in taxa.items() for iso,y,count in v[source]))
        put('eppo', 'taxon iso3 region status eppo_code source',
            ((k,i,r,s,c,'https://gd.eppo.int/taxon/'+c+'/distribution')
             for k,v in taxa.items() for i,r,s,c in v['states']))
        put('reports', 'taxon iso3 date source type event_id title url',
            ((k,e['iso'],e['date'],e['source'],e['type'],e['id'],e['title'],e['url'])
             for k,v in taxa.items() for e in v['events']))
        put('qpd', 'taxon qpd_name run period pixels low mid high centroid_lat threshold test_auc tss flags',
            ((k,c['name'],result['qpd']['run'],p,s['pixels'],s['low'],s['mid'],s['high'],
              s['centroid_lat'],s['threshold'],s['test_auc'],s['tss'],';'.join(c['flags']))
             for k,v in taxa.items() if (c:=v.get('climate')) for p,s in c['series'].items()))
        if 'botany' in result:
            b = result['botany']
            put('plant_habitat','wcvp_id accepted_name family life_form published_biome native_regions introduced_regions excluded ipni',
                ((pid,p['name'],p['family'],p['form'],p['biome'],len(p['native']),len(p['introduced']),p['excluded'],p['ipni'])
                 for pid,p in b['plants'].items()))
            put('habitat_summary','published_biome unique_species percent_of_catalog',
                ((k,v,round(v*100/len(b['plants']),3)) for k,v in b['biomes'].most_common()))
            put('botanical_checklist','wcvp_id area_code_l3 area_name status',
                ((pid,iso,b['regions'][iso][0],kind) for pid,p in b['plants'].items()
                  for kind in ('native','introduced') for iso in p[kind]))
            put('name_resolution','source_label wcvp_id accepted_name',
                ((name,pid,b['plants'][pid]['name']) for name,pid in b['by_label'].items()))
            z.writestr('plant_sources.json',json.dumps({k:b[k] for k in ('sources','stats','unresolved','ambiguous')},ensure_ascii=False,indent=2))
            if 'fit' in b:
                fit=b['fit']
                put('plant_response','wcvp_id plant_name source_code source_label temperature_C annual_mm soil_pH temp_fit rain_fit pH_fit limiting_score',
                    ((pid,b['plants'][pid]['name'],item['code'],item['label'],*fit['reference'],*item['reference'])
                      for pid,item in fit['traits'].items()))
                z.writestr('response_sources.json',json.dumps({k:v for k,v in fit.items() if k!='traits'},indent=2))
        z.write(out/'audit.json','audit.json')
        z.writestr('sources.json', json.dumps({k:result[k] for k in ('directory_date','reports_date','qpd','has_runs','countries')}, ensure_ascii=False, indent=2))
        if (HERE/'README.md').exists():
            z.write(HERE/'README.md','README.md')
    dest.with_suffix('.tmp').replace(dest)


def standalone(site, out):
    legacy = site/'legacy.html'
    template = (legacy if legacy.exists() else site/'index.html').read_text(encoding='utf-8')
    template = template.replace('href="../', 'href="https://plantvirusdb.top/')
    template = template.replace('<link rel="stylesheet" href="atlas.css">',
                                '<style>'+(site/'atlas.css').read_text(encoding='utf-8')+'</style>')
    for file in ('atlas-data.js', 'atlas.js'):
        code = (site/file).read_text(encoding='utf-8').replace('</script', r'<\/script')
        template = template.replace(f'<script defer src="{file}"></script>', '')
        template = template.replace('</body>', '<script>'+code+'</script>\n</body>')
    write(out/'PVDP-atlas.html', template)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    optional = ap.add_mutually_exclusive_group()
    optional.add_argument('--runs', type=Path, help='Reviewed species-level SRA detections TSV')
    optional.add_argument('--sra-db', type=Path, help='Read-only sra_detail.db from the surveillance module')
    ap.add_argument('--data', type=Path, default=DATA)
    ap.add_argument('--site', type=Path, default=SITE)
    ap.add_argument('--out', type=Path, default=OUT)
    args = ap.parse_args()
    d = args.data
    directory = read(d/'virus_directory.json')
    a = Atlas(directory['species'], read(d/'virus_aliases.json'), read(d/'country_names.json')['names'])
    load_tsv(a, d/'Plant_Virus_Full.Info.tsv')
    with (d/'host_analysis/virus_host_range.tsv').open(encoding='utf-8-sig', newline='') as f:
        a.host_catalog(csv.DictReader(f, delimiter='\t'))
    if args.runs:
        load_tsv(a, args.runs, True)
    if args.sra_db:
        load_sra(a, args.sra_db, d/'plant_virus_taxonomy_crosswalk.tsv')
    a.reports(read(d/'outbreak_context.json'))
    a.eppo(read(d/'eppo_taxonomy.json')['nodes'], d/'eppo_extras')
    qpd = read(HERE/'qpd_summary.json')
    a.climate(qpd, read(d/'qpd_virus_taxa.json')['taxa'])
    result = a.finish(read(d/'visitor_world_paths.json'), qpd, bool(args.runs or args.sra_db))
    result['directory_date'] = directory['generated_at'][:10]
    result['reports_date'] = read(d/'outbreak_summary.json')['generated_at'][:10]
    audit = dict(stats=a.audit, unmatched=a.missing, table_only=result['table_only'])
    cache = d/'host_analysis/plant_profiles.json'
    if cache.exists():
        profiles = read(cache)
        for name, expected in profiles['sources']['local'].items():
            if hashlib.sha256((cache.parent/name).read_bytes()).hexdigest() != expected:
                raise ValueError('Host catalog changed. Rebuild plant_profiles.json with botany.py')
        attach_plants(result,profiles)
        audit['botany'] = profiles['stats']
        fit_path = cache.with_name('plant_fit.json')
        if fit_path.exists():
            fit = read(fit_path)
            if fit['catalog_sha256'] != hashlib.sha256(cache.read_bytes()).hexdigest():
                raise ValueError('Plant profiles changed. Run plant_fit.py before rebuilding.')
            profiles['fit'] = fit
            audit['plant_fit'] = fit['stats']
    write(args.out/'audit.json', json.dumps(audit, indent=2, ensure_ascii=False)+'\n')
    encoded = json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    write(args.site/'atlas-data.js', 'window.PVDP_ATLAS='+encoded+';\n')
    export_tables(result, args.out)
    if (args.site/'index.html').exists():
        standalone(args.site, args.out)
    print(json.dumps(a.audit, indent=2))
    print('Unmapped:', {k:sum(v.values()) for k,v in a.missing.items()})


if __name__ == '__main__':
    main()
