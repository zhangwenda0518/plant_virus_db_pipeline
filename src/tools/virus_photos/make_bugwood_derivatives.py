# -*- coding: utf-8 -*-
"""Build 1536x1024 / 768x512 display copies from the Bugwood 3072x2048
originals (downloaded by scrape_bugwood.py --size 3072x2048).

Originals stay untouched in bugwood_harvest/images_3072/; derivatives keep
the same <imgnum>.jpg name so metadata joins on imgnum.

Usage
-----
    python make_bugwood_derivatives.py            # 1536 + 768
    python make_bugwood_derivatives.py --sizes 768x512
"""
from __future__ import annotations

import argparse
import glob
import os
import sys

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "bugwood_harvest")
SRC = os.path.join(OUT, "images_3072")


def size_dir(spec: str) -> str:
    return os.path.join(OUT, f"images_{spec.split('x')[0]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", default="1536x1024,768x512")
    ap.add_argument("--quality", type=int, default=88)
    args = ap.parse_args()

    files = sorted(glob.glob(os.path.join(SRC, "*.jpg")))
    if not files:
        sys.exit(f"no originals in {SRC}")
    print(f"originals: {len(files)}")

    jobs = []
    for spec in args.sizes.split(","):
        w, h = (int(x) for x in spec.strip().split("x"))
        jobs.append((spec, w, h, size_dir(spec)))
        os.makedirs(size_dir(spec), exist_ok=True)

    made = skipped = failed = 0
    for i, src in enumerate(files, 1):
        num = os.path.splitext(os.path.basename(src))[0]
        for spec, w, h, dest in jobs:
            dst = os.path.join(dest, num + ".jpg")
            if os.path.exists(dst) and os.path.getsize(dst) > 5000:
                skipped += 1
                continue
            try:
                with Image.open(src) as im:
                    im = im.convert("RGB")
                    im.thumbnail((w, h), Image.LANCZOS)
                    tmp = dst + ".tmp"
                    im.save(tmp, "JPEG", quality=args.quality, optimize=True)
                os.replace(tmp, dst)
                made += 1
            except Exception as e:  # noqa: BLE001
                failed += 1
                print(f"  {num} {spec}: {str(e)[:80]}")
        if i % 200 == 0:
            print(f"  {i}/{len(files)} | made {made} | skipped {skipped} | failed {failed}",
                  flush=True)
    print(f"done: made {made}, skipped {skipped}, failed {failed}")


if __name__ == "__main__":
    main()
