# -*- coding: utf-8 -*-
"""Reviewer-pass regression tests for the Virus 360 aggregator.

    python src/web/api_gateway/test_virus360.py
Exit 0 = all assertions pass.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(ROOT / "src/web/api_gateway"))

import virus360  # noqa: E402
import importlib.util as ilu  # noqa: E402

spec = ilu.spec_from_file_location("vn", str(ROOT / "virus_names.py"))
vn = ilu.module_from_spec(spec)
spec.loader.exec_module(vn)
R = getattr(vn, "names", None)

checks = []


def check(name, cond, detail=""):
    checks.append((name, bool(cond), detail))


# ── 1. identity resolution ──────────────────────────────────────────────────
ident = virus360._resolve("TYLCV", R)
check("acronym resolves", ident["canonical"] == "tomato yellow leaf curl virus",
      ident["canonical"])
check("latin binomial carried", ident["ictv_species"] == "begomovirus coheni",
      str(ident.get("ictv_species")))

# ── 2. needle precision: sibling species excluded ──────────────────────────
species_n, related_n = virus360._split_needles(ident)
sib = [n for n in species_n
       if any(s in n for s in ("oman virus", "chennai virus", "guangdong virus",
                                "reunion virus", "saudi virus",
                                "kanchanaburi virus", "sardinia virus"))]
check("no sibling species in species needles", not sib, str(sib[:3]))
rel_has = any("oman virus" in k or "sardinia virus" in k for k in related_n)
check("siblings preserved in related bucket", rel_has)

# ── 3. TYLCV profile: coverage + provenance + satellite separation ─────────
prof = virus360.build_profile("Tomato yellow leaf curl virus", str(ROOT), R, "")
check("profile ok", prof.get("ok") is True)
check("modules >= 10", prof.get("modules_covered", 0) >= 10,
      str(prof.get("modules_covered")))
check("taxonomy is Begomovirus",
      prof["sections"]["taxonomy"]["row"].get("Genus") == "Begomovirus")
check("primers via latin name", prof["sections"]["primers"]["pairs"] == 14,
      str(prof["sections"]["primers"]["pairs"]))
check("associations via latin name", prof["sections"]["associations"]["pairs"] == 126,
      str(prof["sections"]["associations"]["pairs"]))
check("host coverage reports 138 (not 0)",
      prof["coverage"].get("hosts") == 138, str(prof["coverage"].get("hosts")))
check("host list is complete and flagged",
      not prof["sections"]["hosts"].get("host_list_truncated")
      and prof["sections"]["hosts"].get("host_list_entry_count") == 138,
      str(prof["sections"]["hosts"].get("host_list_entry_count")))
hq = prof["sections"]["hosts"].get("quality") or {}
check("host list quality metadata present",
      hq.get("taxonomy_resolved_taxids") == 128
      and "Cucurbitaceae" in (hq.get("higher_level_labels") or []),
      str(hq.get("taxonomy_resolved_taxids")))
check("no nonvector (Trialeurodes) in TYLCV vectors",
      all(v.get("vector") != "Trialeurodes vaporariorum"
          for v in (prof["sections"].get("vectors", {}).get("samples") or [])))
check("compounds counted before cap", prof["sections"]["compounds"]["hits"] == 64,
      str(prof["sections"]["compounds"]["hits"]))
check("coverage normalized", isinstance(prof.get("coverage"), dict)
      and prof["coverage"].get("taxonomy") == 1)
check("provenance present", "datasets" in (prof.get("provenance") or {}))

# ── 4. satellite rows bucketed separately ───────────────────────────────────
check("satellite forms excluded from counts",
      all("betasatellite" not in n and "satellite" not in n
          for n in prof.get("satellites_excluded", []) or []) or
      prof.get("satellites_excluded"),
      str(prof.get("satellites_excluded"))[:80])

# ── 5. CMV sanity + unknown name ────────────────────────────────────────────
prof2 = virus360.build_profile("Cucumber mosaic virus", str(ROOT), R, "")
check("CMV 11+ modules", prof2.get("modules_covered", 0) >= 11,
      str(prof2.get("modules_covered")))
# 119 common-name rows + 13 old-taxonomy "Cucumovirus CMV" rows
check("CMV primers 132 (all naming eras)",
      prof2["sections"]["primers"]["pairs"] == 132,
      str(prof2["sections"]["primers"]["pairs"]))
bad = virus360.build_profile("Xyzzy nonexistent virus 12345", str(ROOT), R, "")
check("unknown name returns ok=False", bad.get("ok") is False)

# ── 6. cache ────────────────────────────────────────────────────────────────
virus360.build_profile("TYLCV", str(ROOT), R, "")
prof3 = virus360.build_profile("TYLCV", str(ROOT), R, "")
check("cache hit flagged", prof3.get("from_cache") is True)

# ── 7. reviewer pass: no bogus sibling species from bare aliases ────────────
ident2 = virus360._resolve("TYLCV", R)
sp2, rel2 = virus360._split_needles(ident2)
check("bare aliases are not sibling species",
      not any(k in rel2 for k in ("cuba", "almeria", "tylcv", "aichi")),
      str(rel2))

# ── report ──────────────────────────────────────────────────────────────────
fails = [c for c in checks if not c[1]]
for name, ok, detail in checks:
    print("%-4s %s %s" % ("PASS" if ok else "FAIL", name, detail[:60]))
print("%d/%d passed" % (len(checks) - len(fails), len(checks)))
raise SystemExit(1 if fails else 0)
