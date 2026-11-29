#!/usr/bin/env python3
"""Download GenBank flat files (with CDS features) for plant-virus families.

Source of truth for the accession list: family_manifest/*.acc, produced by
build_manifest.py from ICTV VMR (Host source in PLANT_HOST_SOURCES, family
blacklist applied).  One .gb file per accession, so a failed/partial download
can be resumed by simply re-running.

    python3 fetch_genbank.py --manifest-dir family_manifest --out gb --workers 8
"""
import argparse
import os
import sys
import time
import urllib.parse
import urllib.request

BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
UA = "plant-virus-db-pipeline/1.0 (research; contact: zhangwenda)"


def fetch(acc, retries=6):
    q = urllib.parse.urlencode({
        "db": "nucleotide", "id": acc,
        "rettype": "gbwithparts", "retmode": "text",
    })
    url = f"{BASE}?{q}"
    delay = 3.0
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=120) as r:
                data = r.read().decode("utf-8", "replace")
            if data.startswith("LOCUS") or "LOCUS" in data[:200]:
                return data
            if "Error" in data[:300] or not data.strip():
                raise ValueError(f"bad payload: {data[:120]!r}")
            return data
        except Exception as e:
            if attempt == retries - 1:
                raise
            # NCBI throttles hard on bursts: 429 needs a much longer cool-off
            cool = 20.0 if "429" in str(e) else delay
            time.sleep(cool)
            delay *= 2
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest-dir", default="family_manifest")
    ap.add_argument("--out", default="gb")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--sleep", type=float, default=0.12,
                    help="seconds between requests per worker (NCBI: <=3/s without API key)")
    ap.add_argument("--limit", type=int, default=0, help="debug: only first N per family")
    args = ap.parse_args()

    from concurrent.futures import ThreadPoolExecutor, as_completed

    os.makedirs(args.out, exist_ok=True)
    families = sorted(f[:-4] for f in os.listdir(args.manifest_dir) if f.endswith(".acc"))
    families = [f for f in families if f != "ALL"]
    print(f"families: {len(families)}", flush=True)

    total = done = skipped = failed = 0
    for fam in families:
        accs = [l.strip() for l in open(os.path.join(args.manifest_dir, f"{fam}.acc")) if l.strip()]
        if args.limit:
            accs = accs[:args.limit]
        d = os.path.join(args.out, fam)
        os.makedirs(d, exist_ok=True)
        todo = [a for a in accs if not (os.path.exists(os.path.join(d, a + ".gb"))
                                        and os.path.getsize(os.path.join(d, a + ".gb")) > 200)]
        skipped += len(accs) - len(todo)
        total += len(accs)
        if not todo:
            print(f"[{fam}] all {len(accs)} present", flush=True)
            continue

        def work(a):
            time.sleep(args.sleep)
            try:
                txt = fetch(a)
                if not txt:
                    return a, "empty"
                p = os.path.join(d, a + ".gb")
                tmp = p + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(txt)
                os.replace(tmp, p)
                return a, None
            except Exception as e:
                return a, str(e)[:120]

        ok = 0
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(work, a): a for a in todo}
            for fu in as_completed(futs):
                a, err = fu.result()
                if err:
                    failed += 1
                    print(f"  FAIL {fam}/{a}: {err}", flush=True)
                else:
                    ok += 1
        done += ok
        print(f"[{fam}] {ok}/{len(todo)} downloaded (had {len(accs)-len(todo)})", flush=True)

    print(f"\nDONE total={total} downloaded={done} already={skipped} failed={failed}", flush=True)


if __name__ == "__main__":
    main()
