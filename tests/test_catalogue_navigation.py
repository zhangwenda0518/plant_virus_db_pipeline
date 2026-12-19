"""Offline catalogue navigation only: no server requests or scientific jobs."""
import csv
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data/site'
SPEC = importlib.util.spec_from_file_location('catalogue_index', ROOT / 'scripts/build_global_index.py')
index = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(index)
PREFIX = 'https://www.ncbi.nlm.nih.gov/Taxonomy/Browser/wwwtax.cgi?id='


def test_directory_links_are_unambiguous_and_idempotent():
    records = [{'t': 'virus', 'n': 'One', 'a': ['Other name']}]
    rows = [{'ictv_name': name, 'taxids': tid} for name, tid in [
        ('one', '1'), ('Other name', '2'), ('Two', '3'), ('Bad', '4/5'),
        ('Ambiguous', '6'), ('Ambiguous', '7'), ('Shared A', '8'), ('Shared B', '8')]]
    for _ in range(2):
        index.add_directory_links(records, rows)
        assert len(records) == 2
        assert records[1]['u'] == PREFIX + '3'
        assert records[1]['n'] == 'Two'
        assert 'slug' not in records[1]


def test_published_directory_links_reproduce_from_catalogue():
    doc = json.loads((DATA / 'global_search_index.json').read_bytes())
    records = doc['records']
    external = [r for r in records if r['u'].startswith(PREFIX)]
    assert len(external) == doc['meta']['directory_links']['count'] > 0
    original = [r for r in records if not r['u'].startswith(PREFIX)]
    with (DATA / 'species_crosswalk.tsv').open(encoding='utf-8-sig', newline='') as fh:
        index.add_directory_links(original, csv.DictReader(fh, delimiter='\t'))
    assert sorted((r['n'], r['u']) for r in original if r['u'].startswith(PREFIX)) == sorted(
        (r['n'], r['u']) for r in external)
