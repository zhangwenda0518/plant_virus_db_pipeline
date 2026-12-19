# -*- coding: utf-8 -*-
"""Filter the Plantwise image harvest down to virus-attributable photos and
summarise them per ICTV species.

The search AllField=virus returns multi-disorder photo guides and IPM manuals
alongside virus factsheets; a raw PDF image dump therefore contains bacteria,
fungi, insects and weeds.  This step assigns every image a virus species:

  1. PDF-level label (`virus_subtitle` / title) resolves to a virus species ->
     all photos of that factsheet get that species;
  2. otherwise the photo caption resolves, or an ICTV/MSL name is embedded in
     the caption (photo guides);
  3. PDFs whose title names a bacterium/fungus/pest are dropped;
  4. images with no virus attribution are kept in the report as excluded.

Outputs
-------
    plantwise_harvest/plantwise_virus_images.jsonl   filtered, with virus_canon
    plantwise_harvest/plantwise_virus_summary.tsv    per-species counts
    plantwise_harvest/plantwise_virus_stats.json     totals + exclusion reasons
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter, defaultdict

import fitz

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from build_virus_canon import SpeciesResolver  # noqa: E402

HARVEST = os.path.join(HERE, "plantwise_harvest")
IN_JSONL = os.path.join(HARVEST, "plantwise_images.jsonl")
OUT_JSONL = os.path.join(HARVEST, "plantwise_virus_images.jsonl")
OUT_TSV = os.path.join(HARVEST, "plantwise_virus_summary.tsv")
OUT_JSON = os.path.join(HARVEST, "plantwise_virus_stats.json")

NONVIRUS = re.compile(
    r"Xanthomonas|Ralstonia|Pseudomonas|Phytophthora|Fusarium|Colletotrichum|"
    r"Pythium|Rhizoctonia|Sclerotium|Botrytis|Alternaria|Cercospora|"
    r"Erwinia|Pectobacterium|Clavibacter|Streptomyces|Meloidogyne|"
    r"nematode|bacteri(?:um|al)|fung(?:us|al)|oomycete|insect|aphid|whitefly|"
    r"thrips|mite|weevil|borer|caterpillar|moth|beetle|fly\b|bug\b",
    re.I,
)
VIRUS_WORD = re.compile(r"\bvirus\b|viroid", re.I)


def clean_label(s: str) -> str:
    s = re.sub(r"\s+", " ", (s or "")).strip()
    s = re.split(r"(?<=[a-z\)])\.\s", s)[0]
    s = re.split(r";", s)[0]
    return re.sub(r"\s*\([^)]*\)\s*$", "", s).strip(" .;")


SCI_NAME_RE = re.compile(
    r"Scientific name\(s?\)\s*[>:]\s*(.{3,120}?)(?:\n|$)", re.I)
_TEXT_CACHE = {}


def doc_text(doi: str) -> str:
    if doi in _TEXT_CACHE:
        return _TEXT_CACHE[doi]
    safe = re.sub(r"[^0-9A-Za-z._-]", "_", doi)
    path = os.path.join(HARVEST, "pdf", safe + ".pdf")
    text = ""
    if os.path.exists(path):
        try:
            doc = fitz.open(path)
            text = "\n".join(p.get_text() for p in doc)
            doc.close()
        except Exception:  # noqa: BLE001
            text = ""
    _TEXT_CACHE[doi] = text
    return text


def main():
    rows = []
    with open(IN_JSONL, encoding="utf-8") as f:
        for line in f:
            try:
                rows.append(json.loads(line))
            except Exception:  # noqa: BLE001
                continue
    R = SpeciesResolver()
    print(f"images: {len(rows)}")

    stats = Counter()
    per = defaultdict(lambda: {"n": 0, "symptoms": 0, "src/web/site": set(), "captions": 0})
    kept = []
    reasons = Counter()
    for r in rows:
        title = r.get("title") or ""
        raw = r.get("virus_raw") or ""
        cap = r.get("caption") or ""
        pdf_label = clean_label(raw) or clean_label(title)
        # a bacterium/fungus/pest factsheet is not a virus record
        if NONVIRUS.search(pdf_label) and not VIRUS_WORD.search(pdf_label):
            stats["excluded_nonvirus_pdf"] += 1
            reasons["nonvirus_pdf"] += 1
            continue
        sp, _st = R.resolve(pdf_label)
        if not sp:
            sp, _st = R.resolve(clean_label(cap))
        if not sp:
            sp, _nm = R.embedded_match(cap)
        if not sp:
            sp, _nm = R.embedded_match(title)
        if not sp:
            stats["excluded_no_virus"] += 1
            reasons["no_virus_label"] += 1
            continue
        rec = dict(r)
        rec["virus_canon"] = sp
        rec["pdf_label"] = pdf_label
        kept.append(rec)
        stats["kept"] += 1
        st = per[sp]
        st["n"] += 1
        st["src/web/site"].add(r.get("doi") or "")
        if cap:
            st["captions"] += 1
        if re.search(r"symptom|mosaic|mottle|yellow|necro|curl|spot|streak|"
                     r"distort|stunt|wilt|vein", cap, re.I):
            st["symptoms"] += 1

    print(f"kept: {stats['kept']} | non-virus PDFs: {stats['excluded_nonvirus_pdf']} | "
          f"no virus label: {stats['excluded_no_virus']}")
    print(f"species: {len(per)}")
    for sp, st in sorted(per.items(), key=lambda kv: -kv[1]["n"])[:20]:
        print(f"  {st['n']:4d}  {sp}  ({len(st['src/web/site'])} docs)")

    with open(OUT_JSONL, "w", encoding="utf-8") as f:
        for r in kept:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    rows_out = []
    for sp, st in sorted(per.items(), key=lambda kv: -kv[1]["n"]):
        rows_out.append({
            "species": sp,
            "photos": st["n"],
            "symptom_like": st["symptoms"],
            "with_caption": st["captions"],
            "documents": len(st["src/web/site"]),
        })
    with open(OUT_TSV, "w", encoding="utf-8", newline="") as f:
        cols = ["species", "photos", "symptom_like", "with_caption", "documents"]
        f.write("\t".join(cols) + "\n")
        for x in rows_out:
            f.write("\t".join(str(x[c]) for c in cols) + "\n")

    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump({"images": len(rows), "stats": dict(stats),
                   "reasons": dict(reasons), "species": rows_out}, f,
                  ensure_ascii=False, indent=1)
    print("written:", OUT_JSONL, OUT_TSV)


if __name__ == "__main__":
    main()
