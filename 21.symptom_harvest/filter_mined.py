# -*- coding: utf-8 -*-
"""Post-filter mined literature figures before gallery integration.

Keeps figures whose caption contains a concrete symptom phenotype
(mosaic/mottle/chlorosis/necrosis/curl/streak/lesion/spot/stunt/distort/
ringspot/vein clearing/crinkle/blister/puckering) and rejects molecular or
summary figures (gel, PCR, blot, accumulation, table, diagram, sampling,
detected, phylogenetic...).  Image stats are recomputed: rejects table/gel
layouts with high white ratio and low plant ratio.

Usage:
    python filter_mined.py out/pmc/pmc_v3.jsonl out/springer/springer_full.jsonl ...
Output:
    <input>.filtered.jsonl next to each input
"""
from __future__ import annotations

import json
import os
import re
import sys

WORK = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, WORK)
import common as C  # noqa: E402

STRONG = re.compile(
    r"mosaic|mottl|chloros|chlorotic|yellowing|necro|necrotic|leaf curl|curling|"
    r"curl(?:ed|ing)?\b|streak|lesion|ringspot|ring spot|vein clearing|vein banding|"
    r"vein yellow|stunt|distort|deform|wrinkl|blister|puckering|crinkle|bunchy|"
    r"shoestring|fern leaf|oak leaf|enation|bronz|rugos|malformation|spot(?:ting|ted)?\b",
    re.I)
BAD = re.compile(
    r"restriction|digest|gel\b|electrophor|blot|pcr\b|rt-pcr|qpcr|accumulation|"
    r"bombard|gold particle|control plant|asymptomatic|sampling|detected|summary|"
    r"network|heat ?map|diagram|schematic|table|plate\b|well\b|phylogen|"
    r"alignment|sequence|primer|antibod|protein|expression|quantif|titration|"
    r"healthy (?:plant|control)", re.I)


def caption_is_symptom(cap: str) -> bool:
    """Concrete phenotype, or an explicit 'symptoms on leaf/plant/field' phrase."""
    clean = re.sub(r"[A-Za-z0-9\-]+(?:\s+[A-Za-z0-9\-]+){0,6}\s+(?:virus|viroid)",
                   " ", cap or "", flags=re.I)
    # visual-only negatives: phylogeny/table/gel/diagram figures are not photos
    if re.search(r"phylogen|tree|alignment|table|diagram|schematic|"
                 r"heat ?map|network|distribution|bar chart|electrophor|gel|blot",
                 clean, re.I):
        return False
    if STRONG.search(clean):
        return True
    low = clean.lower()
    if "symptom" in low and any(w in low for w in (
            "leaf", "leaves", "plant", "fruit", "field", "shoot", "root",
            "tuber", "seedling")):
        return True
    return False

def main():
    files = sys.argv[1:]
    if not files:
        sys.exit("usage: filter_mined.py FILE...")
    for path in files:
        out = path + ".filtered.jsonl"
        kept = dropped = 0
        with open(path, encoding="utf-8") as f, open(out, "w", encoding="utf-8") as w:
            for line in f:
                try:
                    r = json.loads(line)
                except Exception:  # noqa: BLE001
                    continue
                cap = r.get("caption") or ""
                # strip virus/viroid names so "mosaic virus"/"ringspot virus"
                # does not count as a symptom word
                clean = re.sub(r"[A-Za-z0-9\-]+(?:\s+[A-Za-z0-9\-]+){0,6}\s+(?:virus|viroid)",
                               " ", cap, flags=re.I)
                clean = re.sub(re.escape(r.get("virus_query") or ""), " ", clean, flags=re.I)
                img = os.path.join(WORK, r.get("image") or "")
                if not STRONG.search(clean) or BAD.search(clean) or not os.path.exists(img):
                    dropped += 1
                    continue
                st = C.img_stats(img)
                if st["white_ratio"] > 0.62 and st["plant_ratio"] < 0.10:
                    dropped += 1
                    continue
                r["filter_stats"] = st
                w.write(json.dumps(r, ensure_ascii=False) + "\n")
                kept += 1
        print(f"{path}: kept {kept}, dropped {dropped} -> {out}")


if __name__ == "__main__":
    main()
