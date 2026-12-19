"""Snapshot numeric public dashboard summaries only (not maps or occurrence files)."""
import json
from datetime import date
from pathlib import Path

import requests
from bs4 import BeautifulSoup

HERE = Path(__file__).resolve().parent
URL = 'https://qpests.insect-genome.com/projection-maps/?pest_search=virus'
RUN = 'BCC-CSM2-MR_ssp245'
PERIODS = ('Historical', '2021-2040', '2041-2060', '2061-2080', '2081-2100')


def extract(html, allowed):
    page = BeautifulSoup(html, 'html.parser')
    meta = json.loads(page.find(id='all-maps-data').get_text())
    stats = json.loads(page.find(id='dashboard-data').get_text())['records']
    rows = {}
    for row in stats:
        name = row['species'].replace('_', ' ')
        period = row['time_period']
        if name.casefold() not in allowed or row['run_folder'] != RUN or period not in PERIODS:
            continue
        matches = [m for m in meta if m['scientific_name'] == name and
                   m['time_period'] == period and m['run_folder'] == RUN]
        if len(matches) != 1 or period in rows.get(name, {}):
            raise ValueError(f'Ambiguous QPD row: {name}, {period}')
        model = matches[0]
        counts = [row[k+'_pixels'] for k in ('low_lat', 'mid_lat', 'high_lat', 'total')]
        if not all(type(n) is int and n >= 0 for n in counts) or sum(counts[:3]) != counts[3]:
            raise ValueError(f'Invalid band counts: {name}, {period}')
        if model['threshold_used'] != row['threshold_used']:
            raise ValueError('Threshold disagreement')
        rows.setdefault(name, {})[period] = dict(low=counts[0], mid=counts[1], high=counts[2],
            pixels=counts[3], threshold=row['threshold_used'], tss=model.get('tss'),
            test_auc=model.get('test_auc'), centroid_lat=row.get('centroid_lat'))
    if not rows or any(set(data) != set(PERIODS) for data in rows.values()):
        raise ValueError('Empty/incomplete QPD result; previous snapshot retained')
    return {name: {p: series[p] for p in PERIODS} for name, series in sorted(rows.items())}


def main():
    taxa = json.loads((HERE.parents[2]/'data/site/qpd_virus_taxa.json').read_text(encoding='utf-8'))
    allowed = {t['qpd_name'].casefold() for t in taxa['taxa'] if t['qpd_plant_scope'] == 'plant_virus'}
    r = requests.get(URL, timeout=40)
    r.raise_for_status()
    series = extract(r.content, allowed)
    dest = HERE/'qpd_summary.json'
    if dest.exists() and set(json.loads(dest.read_text(encoding='utf-8'))['series']) - set(series):
        raise ValueError('QPD coverage decreased; review before replacing the snapshot')
    data = dict(url=URL, retrieved=date.today().isoformat(), run=RUN, series=series)
    tmp = dest.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    tmp.replace(dest)
    print(len(series), 'plant taxa;', sum(map(len, series.values())), 'period summaries')


if __name__ == '__main__':
    main()
