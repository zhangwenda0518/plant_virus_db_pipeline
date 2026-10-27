# -*- coding: utf-8 -*-
"""Coverage self-checks for the vector guild tables.

clause_bind() silently ignores a species-level vector whose genus is absent from
GENUS_GUILD, so a gap there costs recall without raising any error: 79 of the 103
curated genera were missing at first, which is why 'Sogatella furcifera' or
'Bactericera cockerelli' sentences produced no record at all.

Run: python test_guilds.py
"""
import resolve_rows
import vipmine as V

FAILED = []


def check(label, ok, detail=""):
    print("%s %s%s" % ("PASS" if ok else "FAIL", label, ("  " + detail) if detail else ""))
    if not ok:
        FAILED.append(label)


missing = [g for g in V.VECTOR_GENERA if g not in V.GENUS_GUILD]
check("every VECTOR_GENERA genus has a GENUS_GUILD tier", not missing, str(missing[:10]))

orphan = sorted(set(V.GENUS_GUILD.values()) - set(V.GUILD_FAMILY))
check("every GENUS_GUILD tier has a GUILD_FAMILY entry", not orphan, str(orphan))

noword = sorted(set(V.GUILD_FAMILY) - set(V.GUILD_WORD))
check("every guild tier has a GUILD_WORD pattern", not noword, str(noword))

drift = [(k, v, resolve_rows.GUILD_FAMILY.get(k)) for k, v in V.GUILD_FAMILY.items()
         if resolve_rows.GUILD_FAMILY.get(k) != v]
check("resolve_rows GUILD_FAMILY mirrors vipmine", not drift, str(drift[:5]))

check("treehopper binds Spissistilus festinus",
      V.clause_bind("Grapevine red blotch virus is transmitted by the treehopper "
                    "Spissistilus festinus.",
                    V.alias_terms(["Grapevine red blotch virus"]),
                    ["Grapevine red blotch virus"])
      == (["Spissistilus festinus"], []))

check("psyllid binds Bactericera cockerelli",
      V.clause_bind("Zebra chip virus is transmitted by the psyllid Bactericera cockerelli.",
                    V.alias_terms(["Zebra chip virus"]), ["Zebra chip virus"])
      == (["Bactericera cockerelli"], []))

print()
if FAILED:
    print("%d FAILED: %s" % (len(FAILED), FAILED))
    raise SystemExit(1)
print("ALL PASS")
