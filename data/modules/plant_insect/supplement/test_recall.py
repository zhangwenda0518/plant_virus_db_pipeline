# -*- coding: utf-8 -*-
"""Recall guards: statements that MUST still bind.

The 'never wrong' rules are easy to over-tighten -- an earlier version dropped real
records because the second-pass clause split was case-insensitive and cut a sentence in
the middle of a virus name ("..., the vector of citrus leprosis virus, showed ..."), which
separated the vector name from the virus name. These cases pin the recall side down.

Run: python test_recall.py
"""
import sys

from vipmine import alias_terms, clause_bind

FAILED = []


def check(label, got, want):
    ok = got == want
    print("%s %s" % ("PASS" if ok else "FAIL", label))
    if not ok:
        print("     got  %r" % (got,))
        print("     want %r" % (want,))
        FAILED.append(label)


def bind(name, sent):
    return clause_bind(sent, alias_terms([name]), [name])


# the vector is named BEFORE the relation, with the virus name inside a parenthetical
check("Brevipalpus is the vector of citrus leprosis virus",
      bind("Citrus leprosis virus",
           "Brevipalpus yothersi, the vector of citrus leprosis virus, showed high "
           "susceptibility to cyflumetofen."),
      (["Brevipalpus yothersi"], []))

check("Sorghum mosaic virus by Rhopalosiphum maidis",
      bind("Sorghum mosaic virus",
           "Sorghum mosaic virus is transmitted by the corn leaf aphid Rhopalosiphum "
           "maidis in a non-persistent manner."),
      (["Rhopalosiphum maidis"], []))

check("Beet curly top Iran virus by leafhopper",
      bind("Beet curly top Iran virus",
           "Beet curly top Iran virus is transmitted by the leafhopper Circulifer "
           "haematoceps."),
      (["Circulifer haematoceps"], []))

check("Maize yellow stripe virus by planthopper",
      bind("Maize yellow stripe virus",
           "Maize yellow stripe virus is transmitted by the planthopper Peregrinus maidis."),
      (["Peregrinus maidis"], []))

check("Wheat mosaic virus is an eriophyid mite-transmitted virus",
      bind("Wheat mosaic virus",
           "Wheat mosaic virus (WMoV) is an eriophyid mite-transmitted virus."),
      ([], ["mite"]))

check("Tulip mild mottle mosaic virus by Olpidium virulentus",
      bind("Tulip mild mottle mosaic virus",
           "Tulip mild mottle mosaic virus is transmitted by Olpidium virulentus."),
      (["Olpidium virulentus"], []))

check("Sugarcane mosaic virus by Rhopalosiphum maidis",
      bind("Sugarcane mosaic virus",
           "Sugarcane mosaic virus is transmitted by Rhopalosiphum maidis."),
      (["Rhopalosiphum maidis"], []))

check("Arabis mosaic virus by Xiphinema diversicaudatum",
      bind("Arabis mosaic virus",
           "Arabis mosaic virus is transmitted by the nematode Xiphinema "
           "diversicaudatum."),
      (["Xiphinema diversicaudatum"], []))

# --- and the neighbours that must stay rejected ---------------------------------------
check("CABYV's aphid is not Melon necrotic spot virus's vector",
      bind("Melon necrotic spot virus",
           "Melon necrotic spot virus was acquired from cucurbit aphid-borne yellows "
           "virus (CABYV), which is transmitted by Aphis gossypii."),
      ([], []))

check("RSV's planthopper is not Rice stripe mosaic virus's vector",
      bind("Rice stripe mosaic virus",
           "Although the leaf stripe mosaic symptom of RSMV-infected plants is similar to "
           "that of rice infected with rice stripe virus (RSV, transmitted by the small "
           "brown planthopper (SBPH; Laodelphax striatellus)), the two viruses differ."),
      ([], []))

print()
if FAILED:
    print("%d FAILED: %s" % (len(FAILED), FAILED))
    sys.exit(1)
print("ALL PASS")
