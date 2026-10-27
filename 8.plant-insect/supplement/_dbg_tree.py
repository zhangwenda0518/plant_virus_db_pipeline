# -*- coding: utf-8 -*-
"""Debug one sentence through clause_bind with the GRBV alias set."""
import vipmine as V

terms = V.alias_terms(["Grapevine geminivirus", "Grapevine red blotch virus", "GRBV",
                       "Grablovirus vitis"])
sent = ("GRBV is transmitted by the treehopper, Spissistilus festinus [Say, 1830] "
        "(Hemiptera: Membracidae), the threecornered alfalfa hopper, in a circulative, "
        "nonpropagative manner [ 1 , 5 , 9 ].")
print("has_name:", V.has_name(sent, terms))
print("binomials:", V.vector_binomials(sent))
print("transmit_rel:", bool(V.TRANSMIT_REL.search(sent)))
print("clause_bind:", V.clause_bind(sent, terms, ["Grapevine geminivirus", "GRBV"]))
print()
for s in V.CLAUSE_SPLIT.split(sent):
    print("clause:", repr(s[:90]))
print()
print("guild word treehopper present in GUILD_WORD:", "treehopper" in V.GUILD_WORD)
