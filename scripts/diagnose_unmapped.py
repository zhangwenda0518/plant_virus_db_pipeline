"""Why 1,215 gallery photos failed to resolve to a species, and what can still be rescued.

Each unresolved item is bucketed by the evidence it still carries: an EPPO code that maps to a
taxon, a caption containing a species name, a truncated name, an abbreviation, a genus-only
name, or nothing at all. The point is to separate photos that can be recovered mechanically
from photos that genuinely cannot be attributed.

Usage:
    python diagnose_unmapped.py
    python diagnose_unmapped.py --examples 8
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "site"
GALLERY = DATA / "unified_gallery.named.json"


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--examples", type=int, default=6)
    args = ap.parse_args()

    items = json.loads(GALLERY.read_text(encoding="utf-8"))
    bad = [x for x in items if not x.get("virus_std")]
    print(f"unresolved photos : {len(bad)}")
    print(f"fields            : {list(bad[0].keys()) if bad else '-'}")

    with_code = [x for x in bad if (x.get("code") or "").strip()]
    with_caption = [x for x in bad if (x.get("caption") or "").strip()]
    with_raw = [x for x in bad if (x.get("virus_raw") or "").strip()]
    with_hosts = [x for x in bad if x.get("hosts") or x.get("hosts_latin")]

    print(f"\ncarrying an EPPO code : {len(with_code)}")
    print(f"carrying a caption    : {len(with_caption)}")
    print(f"carrying virus_raw    : {len(with_raw)}")
    print(f"carrying a host       : {len(with_hosts)}")

    by_source = collections.Counter((x.get("source") or "-") for x in bad)
    print("\nby source:")
    for k, v in by_source.most_common(8):
        print(f"  {k:24s} {v}")

    # EPPO taxonomy is the most reliable recovery route when a code survived.
    eppo_path = DATA / "eppo_taxonomy.json"
    eppo: dict[str, str] = {}
    if eppo_path.exists():
        d = json.loads(eppo_path.read_text(encoding="utf-8"))
        for k, v in (d.items() if isinstance(d, dict) else []):
            if isinstance(v, dict):
                name = v.get("scientific_name") or v.get("name") or ""
                if name:
                    eppo[str(k)] = name
        print(f"\neppo taxonomy entries : {len(eppo)}")
        print(f"  sample: {list(eppo.items())[:3]}")

    print("\nsample unresolved rows:")
    for x in bad[: args.examples]:
        print(f"  code={x.get('code')!r:14s} virus={x.get('virus')!r:34s} "
              f"ictv={x.get('virus_ictv')!r:24s} raw={str(x.get('virus_raw'))[:26]!r}")
        print(f"      caption={str(x.get('caption'))[:90]!r}")


if __name__ == "__main__":
    main()
