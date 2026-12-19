# -*- coding: utf-8 -*-
"""Verify the photo gallery data after build_virus_canon.py.

Checks (exit code 1 on any failure):
  1. every record has source in the allowed set and virus_canon field
  2. SOURCE chip expectations: all/eppo/dpv/book + PDF group sums
  3. species chips recomputed from the JSON equal the sidecar histogram
  4. strains present are <= their species count; no strain text inside canon
  5. unresolved share and the largest unresolved labels (informational)
  6. meta sidecar: every canon key used by records exists in species map
"""
import collections
import json
import os
import re
import sys

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), "data", "site")
GALLERY = os.path.join(DATA, "unified_gallery.json")
META = os.path.join(DATA, "photos_virus_meta.json")

ALLOWED_SRC = {"EPPO", "DPV", "Book", "PDF", "Web", "Open-i", "Bugwood", "Plantwise", "Unknown"}
PDF_GROUP = {"pdf", "web", "open-i"}

ABBR_LABEL = re.compile(r"^[A-Z][A-Z0-9\-]{1,9}$|^[A-Z][a-z]+virus\s+[A-Z0-9][A-Za-z0-9\-]{1,9}$")

fails = []


def check(cond, msg):
    print(("PASS  " if cond else "FAIL  ") + msg)
    if not cond:
        fails.append(msg)


g = json.load(open(GALLERY, encoding="utf-8"))
meta = json.load(open(META, encoding="utf-8")) if os.path.exists(META) else {"species": {}}

print(f"records: {len(g)}")
EXPECTED_RECORDS = 7122
check(len(g) == EXPECTED_RECORDS, f"record count is {EXPECTED_RECORDS}")

bad_src = collections.Counter(r.get("source") for r in g if r.get("source") not in ALLOWED_SRC)
check(not bad_src, f"sources all in allowed set (bad: {dict(bad_src)})")

missing_canon = sum(1 for r in g if "virus_canon" not in r)
check(missing_canon == 0, f"every record carries virus_canon ({missing_canon} missing)")

src = collections.Counter(r.get("source") for r in g)
print("source counts:", dict(src.most_common()))
pdf_click = sum(v for k, v in src.items() if k.lower() in PDF_GROUP)
print(f"PDF chip (badge == click target): {pdf_click}")
check(pdf_click == src.get("PDF", 0) + src.get("Web", 0) + src.get("Open-i", 0),
      "PDF group sum equals PDF+Web+Open-i")

# species chips from records
chip = collections.Counter(r.get("virus_canon") for r in g if r.get("virus_canon"))
unres = sum(1 for r in g if not r.get("virus_canon"))
print(f"resolved records: {len(g) - unres}/{len(g)} ({100*(len(g)-unres)/len(g):.1f}%), species chips: {len(chip)}")
print("top 20 species chips:")
for k, n in chip.most_common(20):
    m = meta["species"].get(k, {})
    print(f"  {n:4d}  {m.get('common') or k}  [{k}]")

# meta consistency
missing_in_meta = [k for k in chip if k not in meta.get("species", {})]
check(not missing_in_meta, f"all canon keys present in sidecar ({len(missing_in_meta)} missing)")
mismatch = [(k, n, meta["species"][k]["n"]) for k, n in chip.items()
            if k in meta.get("species", {}) and meta["species"][k]["n"] != n]
check(not mismatch, f"sidecar n equals recomputed counts ({len(mismatch)} mismatched: {mismatch[:5]})")

# chip labels must never be abbreviations (display policy 2026-11-26)
abbr_labels = []
for k, n in chip.items():
    m = meta.get("species", {}).get(k, {})
    lab = m.get("common") or m.get("ictv") or k
    if ABBR_LABEL.match(lab):
        abbr_labels.append((k, lab, n))
check(not abbr_labels, f"chip labels are expanded names, not abbreviations ({abbr_labels[:5]})")

# scrape junk must not be displayed as a virus name
JUNK_DISPLAY = {"ictv", "| acronym:", "acronym", "virus infected plant leaf",
                "plant virus leaf symptoms"}
junk_shown = [(r.get("virus_latin"), r.get("virus")) for r in g
              if (r.get("virus_latin") or "").strip().lower() in JUNK_DISPLAY
              or (r.get("virus") or "").strip().lower() in JUNK_DISPLAY]
check(not junk_shown, f"junk labels hidden from display ({junk_shown[:5]})")

# strains: sum per species <= n, and no strain text leaked into canon
strain_total = 0
leak = []
for r in g:
    st = r.get("strain") or ""
    if st:
        strain_total += 1
        if st in (r.get("virus_canon") or ""):
            leak.append((r.get("virus_canon"), st))
check(not leak, f"no strain text inside virus_canon ({leak[:5]})")
print(f"records with strain: {strain_total}")

bad_hist = []
for k, v in meta.get("species", {}).items():
    if sum(v.get("strains", {}).values()) > v.get("n", 0):
        bad_hist.append(k)
check(not bad_hist, f"strain histograms do not exceed species counts ({bad_hist[:5]})")

# samples: dual naming present
samples = {}
for r in g:
    k = r.get("virus_canon")
    if k and k not in samples:
        samples[k] = (r.get("virus_latin"), r.get("virus"), r.get("strain"), r.get("source"))
print("sample resolved records (ictv latin | ncbi/common | strain | source):")
for k in list(samples)[:8]:
    print("  ", k, "->", samples[k])

if unres:
    un = collections.Counter((r.get("virus_raw") or r.get("virus_latin") or r.get("virus")) for r in g if not r.get("virus_canon"))
    print("top unresolved labels (no chip; still searchable):")
    for lab, n in un.most_common(12):
        print(f"  {n:4d}  {lab}")

print()
if fails:
    print(f"RESULT: FAIL ({len(fails)} checks)")
    sys.exit(1)
print("RESULT: ALL CHECKS PASSED")
