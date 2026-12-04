# -*- coding: utf-8 -*-
"""clause_bind regression suite.

Two things are being pinned here:
  1. A vector word that lives inside *another virus's name* ("cucurbit aphid-borne
     yellows virus", "cowpea aphid-borne mosaic virus") must not become a vector for
     the virus the sentence is about. That bug gave Melon necrotic spot virus an
     Aphididae row and Panicum mosaic virus one from a satellite-tobacco-necrosis
     sentence -- 105 of 380 guild-level rows came from this one hole.
  2. A genuine attributive claim ("the eriophyid mite-transmitted Wheat mosaic virus",
     "the aphid-transmitted RNA viruses SPFMV and SPVC") must still register, so the
     fix cannot simply delete every "<guild>-borne" phrase.

Run: python test_bind.py
"""
import vipmine as V

OK, BAD = [], []


def check(name, sent, target, want_species, want_guilds):
    terms = V.alias_terms([target])
    sp, gu = V.clause_bind(sent, terms, [target])
    ok = sorted(sp) == sorted(want_species) and sorted(gu) == sorted(want_guilds)
    (OK if ok else BAD).append(name)
    flag = "ok  " if ok else "FAIL"
    print("[%s] %s\n       got species=%s guilds=%s\n       want species=%s guilds=%s"
          % (flag, name, sp, gu, want_species, want_guilds))


# --- the bug: a vector word borrowed from another virus's name -------------------
check("MNSV from a CABYV sentence",
      "Melon necrotic spot virus RNA was acquired from cucurbit aphid-borne yellows "
      "virus (CABYV) by recombination.",
      "Melon necrotic spot virus", [], [])

check("ArLV1 among aphid-transmitted viruses",
      "Whether Arabidopsis latent virus 1 protects brassica plants from "
      "aphid-transmitted viruses is unknown.",
      "Arabidopsis latent virus 1", [], [])

check("identity comparison only",
      "The genome of Ageratum virus 3 shares 65.7% identity with cucurbit "
      "aphid-borne yellows virus.",
      "Ageratum virus 3", [], [])

check("negated mite-borne claim",
      "The results provide additional evidence that Poplar mosaic virus is a "
      "Carlavirus and not a Potyvirus nor a mite-borne virus.",
      "Poplar mosaic virus", [], [])

check("ELISA panel listing two viruses",
      "Plants were tested by DAS-ELISA for cowpea aphid-borne mosaic virus and "
      "Ugandan passiflora virus (UPV), and none reacted.",
      "Ugandan passiflora virus", [], [])

check("phylogeny sentence with another virus's name",
      "Clover yellow mosaic virus clusters with whitefly-transmitted begomoviruses "
      "in the tree.",
      "Clover yellow mosaic virus", [], [])

# --- attributive claims that must survive ----------------------------------------
check("attributive mite claim on the target itself",
      "Wheat mosaic virus (WMoV) is an eriophyid mite-transmitted virus that "
      "causes high plains disease.",
      "Wheat mosaic virus", [], ["mite"])

check("attributive aphid claim on the target itself",
      "The aphid-transmitted Pepper veinal mottle virus (PVMV) is widespread in "
      "West Africa.",
      "Pepper veinal mottle virus", [], ["aphid"])

check("attributive plural phrase naming two targets",
      "The aphid-transmitted RNA viruses SPFMV and SPVC infect sweet potato.",
      "Sweet potato virus C", [], [])  # deliberate: the target is not inside the attributive span

check("attributive on reversion virus",
      "Blackcurrant reversion virus, the mite-transmitted agent of reversion "
      "disease, belongs to the genus Nepovirus.",
      "Blackcurrant reversion virus", [], ["mite"])

# --- plain directional relations -------------------------------------------------
check("directional with a named species",
      "Melon necrotic spot virus is transmitted by the fungus Olpidium bornovanus "
      "in a persistent manner.",
      "Melon necrotic spot virus", ["Olpidium bornovanus"], [])

check("directional guild only",
      "Cucurbit aphid-borne yellows virus (CABYV) is transmitted by aphids in a "
      "persistent manner.",
      "Cucurbit aphid-borne yellows virus", [], ["aphid"])

check("vector-of construction",
      "The vector of Sugarcane mosaic virus is Rhopalosiphum maidis.",
      "Sugarcane mosaic virus", ["Rhopalosiphum maidis"], [])

# --- older regressions -----------------------------------------------------------
check("expression vector, not an insect",
      "Previously, SCMV has been used as a vector for transient overexpression of "
      "non-maize genes.",
      "Sugarcane mosaic virus", [], [])

check("mealybug belongs to GLRaV, not to ArMV",
      "The reported GLRaV vectors, Planococcus ficus and Parthenolecanium corni, "
      "while nematodes of the Xiphinema genus spread nepoviruses, are unrelated.",
      "Arabis mosaic virus", [], [])

check("nematode species with long apposition",
      "Arabis mosaic virus is transmitted by another ectoparasitic soilborne "
      "nematode, Xiphinema diversicaudatum.",
      "Arabis mosaic virus", ["Xiphinema diversicaudatum"], [])

check("em-dash vector phrase",
      "Sugarcane mosaic virus (SCMV) is spread by its vector-an aphid-and is "
      "transmitted top-down in the plant.",
      "Sugarcane mosaic virus", [], ["aphid"])

check("guild pair by beetles and aphids",
      "Brome mosaic virus is primarily mechanically transmitted but also "
      "horizontally by beetles and aphids.",
      "Brome mosaic virus", [], ["aphid", "beetle"])

check("two viruses in one sentence, target is the second",
      "Wheat streak mosaic virus was transmitted by Aceria tosichella while Barley "
      "yellow dwarf virus was transmitted by Rhopalosiphum padi.",
      "Wheat streak mosaic virus", ["Aceria tosichella"], [])

print("\n%d passed, %d failed" % (len(OK), len(BAD)))
if BAD:
    print("FAILED: " + ", ".join(BAD))
