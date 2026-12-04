# -*- coding: utf-8 -*-
"""Turn cards into VIP-DB rows: resolve lineage and taxonomy, never invent values.

Rules enforced here (user requirement: incomplete is fine, wrong is not):
  * Lineage comes from NCBI lineage minus the leading 'Viruses' root, which is exactly
    the format the existing 1375 rows use.
  * A card's vector must resolve to a real NCBI taxon. A guild mention ('aphid') is
    expanded only to the guild's FAMILY rank (Aphididae), never to a fabricated species.
  * Virus name is the ICTV binomial when NCBI knows it, otherwise the search name.
  * Anything unresolvable is left blank and the row is dropped rather than guessed.
"""
import csv
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vipmine import tax_lookup, tax_get  # noqa: E402

# Guild -> the family that actually vectors plant viruses. The nematode entry is
# Longidoridae (Xiphinema/Longidorus) rather than Nematoda: the phylum is far too
# broad to stand in for 'a nematode vector'.
GUILD_FAMILY = {
    "aphid": "Aphididae", "whitefly": "Aleyrodidae", "thrips": "Thripidae",
    "leafhopper": "Cicadellidae", "planthopper": "Delphacidae",
    "treehopper": "Membracidae", "psyllid": "Psyllidae", "triozid": "Triozidae",
    "mealybug": "Pseudococcidae", "beetle": "Chrysomelidae",
    "coccinellid": "Coccinellidae", "scarab": "Scarabaeidae",
    "mite": "Eriophyidae", "tenuipalpid": "Tenuipalpidae",
    "tetranychid": "Tetranychidae",
    "nematode": "Longidoridae", "fungus": "Olpidiaceae",
    "synchytrium": "Synchytriaceae", "physoderma": "Physodermataceae",
}
# Families that may legitimately appear in the Vector column.
VECTOR_FAMILIES = set(GUILD_FAMILY.values())

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "cache")
os.makedirs(CACHE, exist_ok=True)
TAXCACHE = os.path.join(CACHE, "taxonomy.json")


def _load_cache(path):
    if os.path.exists(path):
        try:
            return json.load(io.open(path, encoding="utf-8"))
        except Exception:
            return {}
    return {}


class Tex:
    """NCBI taxonomy resolver with an on-disk cache so reruns stay cheap."""

    def __init__(self):
        self.c = _load_cache(TAXCACHE)

    def save(self):
        json.dump(self.c, io.open(TAXCACHE, "w", encoding="utf-8"), ensure_ascii=False)

    def by_name(self, name):
        if not name:
            return None
        k = "n:" + name.lower()
        if k in self.c:
            return self.c[k]
        t = tax_lookup(name)
        if t and t.get("taxid"):
            t = tax_get(t["taxid"]) or t
        self.c[k] = t or {}
        return self.c[k] or None

    def by_id(self, tid):
        if not tid:
            return None
        k = "i:" + str(tid)
        if k in self.c:
            return self.c[k]
        t = tax_get(str(tid))
        self.c[k] = t or {}
        return self.c[k] or None


def lineage_of(t):
    """NCBI lineage list without the 'Viruses' root, joined like the existing rows."""
    if not t:
        return ""
    parts = list(t.get("lineage_list") or [])
    if parts and parts[0].lower() in ("viruses", "other", "unclassified"):
        parts = parts[1:]
    return "; ".join(parts)


def virus_columns(t, fallback_name):
    """(Virus Name, Virus TaxID, Virus Family, Virus Genus, Lineage)."""
    if not t:
        return fallback_name, "", "", "", ""
    return (t.get("name") or fallback_name, str(t.get("taxid") or ""),
            t.get("family") or "", t.get("genus") or "", lineage_of(t))


def vector_columns(vname, tex):
    """Resolve one vector string to (Order, Family, Genus, Vector, TaxID).

    Accepts a binomial ('Myzus persicae') or a guild token ('aphid'). A guild resolves
    to its vector family and is recorded under the family name, because writing
    'aphid' in the Vector column would create a value the downstream code cannot join.
    A guild whose family is not a recognised vector taxon is refused outright: a
    'nematode' mention must not be written as the phylum Nematoda, which covers
    thousands of non-vector species.
    """
    if not vname:
        return ("", "", "", "", "")
    t = tex.by_name(vname)
    if t and t.get("taxid"):
        # accept only if the resolved rank is usable as a vector identity
        rank = (t.get("rank") or "").lower()
        if rank in ("phylum", "kingdom", "class", "realm", "superkingdom"):
            fam = GUILD_FAMILY.get(vname)
            if not fam:
                return ("", "", "", "", "")
            vname = fam
        else:
            # NCBI leaves the rank field of a node blank in the flat `family`/`genus`
            # columns when the node ITSELF is that rank ('Thrips' is a genus node but
            # its `genus` attribute is empty; 'Aphididae' is a family node with an empty
            # `family` attribute). Fall back to the node's own rank and name, otherwise
            # the Genus column silently loses 'Thrips' and the Family column loses
            # 'Aphididae'.
            fam = t.get("family") or ""
            gen = t.get("genus") or ""
            name = t.get("name") or vname
            if rank == "family" and not fam:
                fam = name
            elif rank == "genus" and not gen:
                gen = name
            return (t.get("order") or "", fam, gen, name, str(t.get("taxid")))
    fam = GUILD_FAMILY.get(vname)
    if fam:
        f = tex.by_name(fam)
        if f and f.get("taxid"):
            # the guild name already IS the family, so never leave that column blank
            return (f.get("order") or "", fam, "",
                    f.get("name") or fam, str(f.get("taxid")))
    return ("", "", "", "", "")


def host_columns(hname, tex):
    if not hname:
        return ("", "")
    t = tex.by_name(hname)
    if t and t.get("taxid"):
        return (t.get("name") or hname, str(t.get("taxid")))
    return ("", "")


if __name__ == "__main__":
    tex = Tex()
    for n in ("Myzus persicae", "aphid", "nematode", "Xiphinema diversicaudatum",
              "Aphididae", "Arabidopsis thaliana"):
        print("%-28s -> %s" % (n, vector_columns(n, tex)))
    print()
    for tid in ("10641", "12271"):
        t = tex.by_id(tid)
        print("%s -> %s" % (tid, virus_columns(t, "")))
    tex.save()
    print("\ncached:", len(tex.c))
