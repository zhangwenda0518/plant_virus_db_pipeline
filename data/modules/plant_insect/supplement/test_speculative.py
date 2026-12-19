# -*- coding: utf-8 -*-
"""Hedged vector claims must never become rows.

Three real cases found by auditing 712 extracted rows:
  * 'We predict that a treehopper could be the vector of ToALCV, but transmission
    assays need to be performed' -- a hypothesis, yet it produced a Membracidae row.
  * 'implying that Tetranychids could also be vectors of RLBV' -- same problem.
  * 'the treehopper species Spissistilus festinus is the likely vector of Grapevine
    red blotch virus' -- the treehopper belongs to a different virus in the same
    sentence, and the hedge marks it as unconfirmed.
And one family mix-up: 'false spider mites of the genus Brevipalpus' must never be
filed under Tetranychidae (spider mites) -- it is Tenuipalpidae.

Run: python test_speculative.py
"""
import vipmine as V

FAILED = []


def check(label, got, want):
    ok = got == want
    print("%s %s%s" % ("PASS" if ok else "FAIL", label,
                       "" if ok else "  got %r want %r" % (got, want)))
    if not ok:
        FAILED.append(label)


def card(name, sent):
    c = V.make_card([name], {"title": name, "abstract": sent, "doi": "10.1/x"}, "")
    if not c:
        return ([], [])
    return (c.get("vector_candidates") or [], c.get("vector_guilds") or [])


check("predicted treehopper vector is rejected",
      card("Tomato apical leaf curl virus",
           "We predict that a treehopper could be the vector of Tomato apical leaf curl "
           "virus (ToALCV), but transmission assays need to be performed to confirm this."),
      ([], []))

check("'could also be vectors' is rejected",
      card("Emaravirus idaeobati",
           "Raspberry leaf blotch virus was detected in some spider mite samples, implying "
           "that Tetranychids could also be vectors of the virus."),
      ([], []))

check("'is the likely vector of' is rejected",
      card("Capulavirus medicagonis",
           "The aphid species Aphis craccivora has been shown to be a vector for Alfalfa "
           "leaf curl virus, and the treehopper species Spissistilus festinus is the likely "
           "vector of Grapevine red blotch virus."),
      ([], []))

check("unhedged transmission still binds",
      card("Grapevine red blotch virus",
           "Grapevine red blotch virus is transmitted by Spissistilus festinus in a "
           "circulative, non-propagative manner."),
      (["Spissistilus festinus"], []))

check("false spider mite is Tenuipalpidae, not a spider mite",
      V.clause_bind("Citrus leprosis virus C transmission is mediated by false spider mites "
                    "of the genus Brevipalpus.",
                    V.alias_terms(["Citrus leprosis virus C"]),
                    ["Citrus leprosis virus C"])[1],
      ["tenuipalpid"])

check("real spider mite is still a tetranychid",
      V.clause_bind("The virus is transmitted by spider mites of the genus Tetranychus.",
                    V.alias_terms(["Tomato spotted wilt virus"]),
                    ["Tomato spotted wilt virus"])[1],
      [])

check("research-objective sentence is rejected",
      card("Japanese hornwort mosaic virus",
           "The objectives of this study are to identify potential insect vectors of KoMV "
           "and to assess the biotic and abiotic factors affecting aphid transmission of "
           "KoMV to calla lily."),
      ([], []))

check("guild word inside the virus name does not vote (mechanical inoculation)",
      card("Cowpea aphid-borne mosaic virus",
           "The plants were inoculated with Cowpea aphid-borne mosaic virus (CABMV), genus "
           "Potyvirus, Cowpea mottle virus (CMeV) and Southern bean mosaic virus (SBMV) "
           "singly and in mixture."),
      ([], []))

check("guild word inside the virus name still yields a declared transmission",
      card("Cowpea aphid-borne mosaic virus",
           "Cowpea aphid-borne mosaic virus is transmitted by diverse aphid species, "
           "including Aphis gossypii, in a non-persistent manner."),
      (["Aphis gossypii"], []))

print()
if FAILED:
    print("%d FAILED: %s" % (len(FAILED), FAILED))
    raise SystemExit(1)
print("ALL PASS")
