#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Mirror the LucaProtApp bundle from the Alibaba Cloud static mirror.

The mirror (http://47.93.21.181/Benchmark/LucaProtApp/) is an nginx autoindex
of the LucaProtApp release: algorithms/ + models/ (incl. trained checkpoint)
+ data/test/ + vocab/.  It is the same content as the GitHub repo's
src/ + models/ + logs/, but served from a domestic host.

Usage:
    python -I fetch_bundle.py <dest_dir> [--include-all]

Default skips tools/ (UniRef/DIAMOND databases, hundreds of GB) and
data/selected_data_for_spend_time/ (benchmark timing sets).
"""
import os
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = "http://47.93.21.181/Benchmark/LucaProtApp/"
SKIP_PREFIX = ("tools/", "data/selected_data_for_spend_time/")

ROW = re.compile(
    r'<a href="([^"]+)">([^<]+)</a>\s+\d+-[A-Za-z]+-\d+ \d+:\d+\s+(\S+)'
)


def listing(url):
    req = urllib.request.Request(url, headers={"User-Agent": "lucaprot-fetch"})
    html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
    dirs, files = [], []
    for m in ROW.finditer(html):
        href, name, size = m.group(1), m.group(2), m.group(3)
        if href == "../":
            continue
        if name.endswith("/"):
            dirs.append(href)
        else:
            files.append((name, size))
    return dirs, files


def human_to_bytes(s):
    s = s.strip()
    if s in ("-", ""):
        return 0
    unit = s[-1]
    mult = {"K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}
    if unit in mult:
        return int(float(s[:-1]) * mult[unit])
    return int(s)


def walk(path, include_all, out):
    try:
        dirs, files = listing(BASE + path)
    except Exception as exc:  # noqa: BLE001
        print("  [warn] listing failed %s: %s" % (path, exc))
        return
    for name, size in files:
        out.append((path + name, human_to_bytes(size)))
    for d in dirs:
        full = path + d
        if not include_all and any(full.startswith(p) for p in SKIP_PREFIX):
            print("  [skip] %s" % full)
            continue
        walk(full, include_all, out)


def download(dest, item):
    rel, size = item
    target = os.path.join(dest, rel.replace("/", os.sep))
    if os.path.exists(target) and os.path.getsize(target) == size:
        return rel, "cached"
    os.makedirs(os.path.dirname(target), exist_ok=True)
    tmp = target + ".part"
    req = urllib.request.Request(BASE + rel, headers={"User-Agent": "lucaprot-fetch"})
    with urllib.request.urlopen(req, timeout=120) as resp, open(tmp, "wb") as fh:
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            fh.write(chunk)
    os.replace(tmp, target)
    return rel, "ok"


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    dest = os.path.abspath(sys.argv[1])
    include_all = "--include-all" in sys.argv
    os.makedirs(dest, exist_ok=True)

    items = []
    walk("", include_all, items)
    total = sum(s for _, s in items)
    print("files=%d total=%.1f MB -> %s" % (len(items), total / 1048576, dest))

    done = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        for rel, status in pool.map(lambda it: download(dest, it), items):
            done += 1
            if status != "cached":
                print("  [%d/%d] %s" % (done, len(items), rel))
    print("done: %d files" % len(items))
    return 0


if __name__ == "__main__":
    sys.exit(main())
