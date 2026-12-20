"""Regression checks for the Explore UI contract and aggregate-only overview."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from urllib.parse import urlsplit

import pandas as pd
import pytest
from bs4 import BeautifulSoup

from src.web.explore_hub import build_index as builder


ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / 'src/web/site'
HUB = ROOT / 'data/site/explore'
TEMPLATE = ROOT / 'src/web/explore_hub/dimension.template.html'


def read(name):
    return json.loads((HUB / name).read_text(encoding='utf-8'))


def test_year_source_and_dynamic_cutoff():
    frame = pd.DataFrame({
        'Collection_Date': ['2030-01-01', 'unknown', '1899', '2035', '1900', None],
        'Release_Date': ['2031', '2032', '2030', '2020', '', None],
    })
    result = builder.record_years(frame, 2032)
    assert result.dropna().to_dict() == {0: 2030, 1: 2032, 4: 1900}
    assert builder.record_years(frame, 2035).loc[3] == 2035
    assert builder.period_bounds(2030, 10, 2032) == (2030, 2032)
    assert builder.period_bounds(2030, 5, 2032) == (2030, 2032)
    assert builder.period_bounds(2010, 5, 2032) == (2010, 2014)


def test_hub_matches_record_denominators_and_annual_series():
    index = read('explore_index.json')
    hub = read('explore_hub.json')
    assert hub == builder.hub_payload(index, hub)
    assert hub['totals'] == index['totals']
    assert hub['generated_at'] == index['generated_at']
    assert len(hub['dimensions']) == 11
    assert (HUB / 'explore_hub.json').stat().st_size < 32 * 1024
    o = hub['overview']
    assert len(o['annual']) == hub['totals']['years']
    assert len({year for year, _ in o['annual']}) == len(o['annual'])
    assert o['annual'] == sorted(o['annual'])
    assert o['covered']['year'] == sum(n for _, n in o['annual'])
    assert o['covered']['iso3'] <= o['covered']['location'] <= hub['totals']['records']
    assert 0 <= o['first_records'] <= hub['totals']['species']
    assert hub['dimensions']['host']['count'] <= o['host_limit']
    assert all(not x.get('top_tags') for x in hub['dimensions'].values())
    assert '公开发布年份' in hub['dimensions']['time']['desc_zh']
    for k, v in hub['dimensions'].items():
        part = read(f'explore_dim_{k}.json')
        assert part['generated_at'] == hub['generated_at']
        assert len(part['dimensions'][k]['rows']) == v['count']
    for key in ('rows_decade', 'rows_5year'):
        buckets = index['dimensions']['time'][key]
        assert sum(r['value'] for r in buckets) == o['covered']['year']
        assert sum(r['value2'] for r in buckets) == o['first_records']


def test_rebuilding_summary_does_not_invent_or_duplicate_releases(tmp_path, monkeypatch):
    index = read('explore_index.json')
    path = tmp_path / 'overview.json'
    monkeypatch.setattr(builder, 'OUT_HUB', str(path))
    builder.write_hub(index)
    original = path.read_bytes()
    builder.write_hub(index)
    assert path.read_bytes() == original
    next_index = copy.deepcopy(index)
    next_index['generated_at'] = '2099-01-01T00:00:00Z'
    next_index['totals']['records'] += 20
    builder.write_hub(next_index)
    versions = json.loads(path.read_text(encoding='utf-8'))['history']
    assert versions[0]['generated_at'] == next_index['generated_at']
    assert versions[1]['generated_at'] == index['generated_at']
    assert versions[0]['records'] - versions[1]['records'] == 20
    assert len(versions) == len({v['generated_at'] for v in versions})
    next_index['totals']['records'] = 0
    previous = path.read_bytes()
    with pytest.raises(ValueError, match='Coverage'):
        builder.write_hub(next_index)
    assert path.read_bytes() == previous


def test_unavailable_strict_baseline_does_not_become_label_count(monkeypatch, tmp_path):
    monkeypatch.setattr(builder, 'DATA', str(tmp_path))
    assert builder.strict_taxonomy_counts() == (None, None)
    source = tmp_path / 'plant_virus_taxonomy_crosswalk.tsv'
    source.write_text('Family\tGenus\nA\tB\n', encoding='utf-8')
    assert builder.strict_taxonomy_counts() == (None, None)
    source.write_text('Family\tGenus\tIn_strict_baseline\nA\tB\t1\nA\tC\t1\nD\tE\t0\n', encoding='utf-8')
    assert builder.strict_taxonomy_counts() == (1, 2)


def test_hub_rejects_mixed_populations_and_impossible_counts():
    index = read('explore_index.json')
    cases = []
    above_population = copy.deepcopy(index)
    above_population['dimensions']['country']['rows'][0]['value2'] = index['totals']['records'] + 1
    cases.append(above_population)
    after_cutoff = copy.deepcopy(index)
    after_cutoff['dimensions']['time']['rows'][0]['sort_key'] = 2099
    cases.append(after_cutoff)
    duplicate_year = copy.deepcopy(index)
    rows = duplicate_year['dimensions']['time']['rows']
    rows[1]['sort_key'] = rows[0]['sort_key']
    cases.append(duplicate_year)
    too_many_first = copy.deepcopy(index)
    too_many_first['dimensions']['time']['rows'][0]['value2'] = index['totals']['species'] + 1
    cases.append(too_many_first)
    wrong_year_total = copy.deepcopy(index)
    wrong_year_total['totals']['years'] += 1
    cases.append(wrong_year_total)
    for case in cases:
        with pytest.raises(ValueError):
            builder.hub_payload(case, read('explore_hub.json'))
        assert builder.hub_payload(index, read('explore_hub.json'))['overview']['host_limit'] == 500


def test_taxonomy_release_is_recorded_only_when_declared(monkeypatch, tmp_path):
    monkeypatch.setattr(builder, 'DATA', str(tmp_path))
    assert builder.taxonomy_release() is None
    manifest = tmp_path / 'download_manifest.json'
    manifest.write_text(json.dumps({'data_version': {'sources': {'ictv': 'unpublished'}}}), encoding='utf-8')
    assert builder.taxonomy_release() is None
    manifest.write_text(json.dumps({'data_version': {'sources': {'ictv': 'msl42 (2026-10-01)'}}}), encoding='utf-8')
    assert builder.taxonomy_release() == 'MSL42'
    manifest.write_text('{}', encoding='utf-8')
    assert builder.taxonomy_release() is None



def test_all_pages_ship_the_shared_accessible_controls():
    pages = list((SITE / 'explore').rglob('index.html'))
    assert len(pages) == 12
    for page in [*pages, TEMPLATE]:
        dom = BeautifulSoup(page.read_text(encoding='utf-8'), 'html.parser')
        ids = [e['id'] for e in dom.find_all(id=True)]
        assert len(ids) == len(set(ids)), page
        assert dom.select_one('main#main #viewActions'), page
        assert dom.select_one('script[src^="/lib/site-nav.js"]'), page
        scripts = [urlsplit(e['src']).path for e in dom.select('script[src]')]
        required = ['/explore/research.js', '/explore/figures.js', '/explore/app.js']
        assert [s for s in scripts if s in required] == required, page
        assert dom.select_one('link[href^="/explore/workspace.css"]')
        for s in scripts:
            if s.startswith('/explore/'):
                assert (SITE / s.lstrip('/')).is_file(), (page, s)
        if page == SITE / 'explore/index.html':
            assert '/explore/hub.js' in scripts
            assert dom.select_one('label[for="dimension-search"]')
            assert dom.select_one('#topic-count[role=status]')
            assert dom.select_one('#overview[aria-busy]')
            assert dom.select_one('#qualityChart') and dom.select_one('#trendChart')
        else:
            assert dom.select_one('#scopeNote')
            assert dom.select_one('#q[aria-label][data-i18n-aria]')
            assert dom.select_one('#resultMeta[role=status]')
            assert dom.select_one('#entries #tableWrap')
    assert (SITE / 'explore/vendor/jspdf.umd.min.js').is_file()
