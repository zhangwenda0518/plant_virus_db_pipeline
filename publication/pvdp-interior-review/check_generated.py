"""Count legacy pages that already load the shared site navigation.
Reads only the HTML paths and the site-nav script tag; never requests a page.
"""
import json
import re
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FAMILIES = ('i', 'virus', 'relations/host', 'relations/mode', 'relations/vector')
NAV = re.compile(rb'<script\b[^>]*\bsrc=["\x27]/lib/site-nav\.js(?:[?][^"\x27]*)?["\x27]', re.I)


def mark(path):
    try:
        return 'linked' if NAV.search(path.read_bytes()) else 'unlinked'
    except OSError:
        return 'unreadable'


def census():
    counts = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        for area in FAMILIES:
            files = list((ROOT/'src/web/site'/area).glob('*/*.html'))
            counts[area] = dict(Counter(pool.map(mark, files)))
    return counts


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    data = census()
    print(json.dumps(data, ensure_ascii=False))
    if args.out:
        args.out.write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n',encoding='utf8')
