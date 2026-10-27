# -*- coding: utf-8 -*-
"""Two guards added after auditing the first corrected pass.

1. next-clause inheritance now requires the target virus to be NAMED in that clause,
   otherwise "RSMV is transmitted by leafhoppers, where the other cytorhabdoviruses are
   transmitted by planthoppers, aphids or unknown vectors" hands the aphids to RSMV.
2. a generic name that is a suffix of a longer catalogue name ("Yellow mosaic virus")
   must not match inside that longer name ("wheat yellow mosaic virus").
"""
from vipmine import alias_terms, clause_bind, has_name

fails = 0


def check(label, got, want):
    global fails
    ok = got == want
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + label + ("" if ok else f"  got={got!r} want={want!r}"))


T_YMV = alias_terms(["Yellow mosaic virus"])
T_WYMV = alias_terms(["Wheat yellow mosaic virus"])
T_RSMV = alias_terms(["Rice stripe mosaic virus", "RSMV"])

# --- guard 2: suffix collision -------------------------------------------------------
s_long_caps = "Wheat yellow mosaic virus (WYMV) is transmitted by Polymyxa graminis zoospores."
check("longer name, capitalised", has_name(s_long_caps, T_YMV), False)
s_long_lower = "Barley yellow mosaic virus is transmitted through soil-borne Polymyxa graminis."
check("longer name, lower case", has_name(s_long_lower, T_YMV), False)
s_exact = "Yellow mosaic virus is transmitted by whiteflies in a persistent manner."
check("bare target name", has_name(s_exact, T_YMV), True)
s_other = "Zucchini yellow mosaic virus (ZYMV) transmission by Aphis gossypii was tested."
check("sibling longer name", has_name(s_other, T_YMV), False)
check("longer target still matches its own name", has_name(s_long_caps, T_WYMV), True)
check("sibling does not match the longer target", has_name(s_other, T_WYMV), False)

# --- guard 1: next-clause inheritance -------------------------------------------------
s_rsmv = ("RSMV is transmitted by leafhoppers, where the other cytorhabdoviruses "
          "are transmitted by planthoppers, aphids or unknown vectors.")
sv, gv = clause_bind(s_rsmv, T_RSMV, ["Rice stripe mosaic virus", "RSMV"])
check("other-virus clause must not donate aphids", "aphid" in " ".join(gv), False)
check("leafhopper still bound", "leafhopper" in " ".join(gv), True)

s_named = ("Sugarcane mosaic virus is widespread in the region, and Sugarcane mosaic virus "
           "is transmitted by Rhopalosiphum maidis.")
sv2, gv2 = clause_bind(s_named, alias_terms(["Sugarcane mosaic virus", "SCMV"]),
                       ["Sugarcane mosaic virus", "SCMV"])
check("named next clause still binds", "Rhopalosiphum maidis" in sv2, True)

# --- guard 3: a parenthesis that belongs to another virus -----------------------------
s_rsv = ("Although the leaf stripe mosaic symptom of RSMV-infected plants is similar to "
         "that of rice infected with rice stripe virus (RSV, transmitted by the small brown "
         "planthopper (SBPH; Laodelphax striatellus)), the two viruses differ.")
sv3, gv3 = clause_bind(s_rsv, T_RSMV, ["Rice stripe mosaic virus", "RSMV"])
check("other virus's parenthetical must not donate a planthopper",
      "planthopper" in " ".join(gv3), False)

s_plain = "The rice stripe mosaic virus is transmitted by leafhoppers in a persistent manner."
sv4, gv4 = clause_bind(s_plain, T_RSMV, ["Rice stripe mosaic virus", "RSMV"])
check("plain sentence still binds its leafhopper", "leafhopper" in " ".join(gv4), True)

print("\n%s" % ("ALL PASS" if fails == 0 else "%d FAILED" % fails))
raise SystemExit(1 if fails else 0)
