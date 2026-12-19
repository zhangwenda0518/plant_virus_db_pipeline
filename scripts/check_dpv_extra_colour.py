"""Are the newly indexed DPV figures colour photographs, or the grayscale plates a filter removed?

filter_grayscale_gallery.py drops black-and-white images from the gallery. The 2,064 DPV files
that were on disk but unreferenced may well be exactly the ones that filter took out, in which
case re-adding them undoes a curation step. Measure before deciding.

Usage:
    python check_dpv_extra_colour.py
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "docs" / "data"


def colour_stats(path: Path) -> tuple[float, float]:
    """Return (fraction of pixels with chroma, mean saturation) using a cheap downscale."""
    from PIL import Image

    with Image.open(path) as im:
        im = im.convert("RGB")
        im.thumbnail((160, 160))
        px = list(im.getdata())
    n = len(px) or 1
    colourful = 0
    sat_sum = 0.0
    for r, g, b in px:
        mx = max(r, g, b)
        mn = min(r, g, b)
        sat = 0 if mx == 0 else (mx - mn) / mx
        sat_sum += sat
        if mx - mn > 25:
            colourful += 1
    return colourful / n, sat_sum / n


def main() -> None:
    gallery = json.loads((DATA / "unified_gallery.json").read_text(encoding="utf-8"))
    batch = [x for x in gallery if x.get("batch") == "dpv_extra_20261212"]
    print(f"newly indexed DPV records: {len(batch)}")

    gray, colour, failed = [], 0, 0
    for x in batch:
        name = (x.get("full") or "").split("/")[-1]
        path = DATA / "dpv_images" / name
        if not path.exists():
            failed += 1
            continue
        try:
            frac, sat = colour_stats(path)
        except Exception:
            failed += 1
            continue
        if frac < 0.06 and sat < 0.06:
            gray.append((name, frac, sat))
        else:
            colour += 1

    print(f"  colour photographs      : {colour}")
    print(f"  effectively grayscale   : {len(gray)}")
    print(f"  unreadable              : {failed}")
    if gray:
        print("\ngrayscale examples:")
        for name, frac, sat in gray[:10]:
            print(f"  {name:58s} chroma {frac:.3f}  sat {sat:.3f}")

    # compare with the DPV records that were already in the gallery
    old = [x for x in gallery if x.get("source") == "DPV" and not x.get("batch")]
    og = 0
    for x in old[:400]:
        name = (x.get("full") or "").split("/")[-1]
        path = DATA / "dpv_images" / name
        if not path.exists():
            continue
        try:
            frac, sat = colour_stats(path)
        except Exception:
            continue
        if frac < 0.06 and sat < 0.06:
            og += 1
    print(f"\nbaseline: {og} grayscale among the first {min(400, len(old))} pre-existing DPV records")


if __name__ == "__main__":
    main()
