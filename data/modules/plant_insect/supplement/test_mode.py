# -*- coding: utf-8 -*-
"""Unit suite for mode_from(). Must be green before any extraction batch runs.

Covers: the six VIP-DB values, the literature hyphen family, and the cases where
returning '' is the CORRECT answer (nematode retention, seed persistence, generic
'persistent' with no transmission verb).
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vipmine import (mode_from, TM_SEMIPERSIST, TM_NONPERSIST,
                     TM_PERSIST_NONPROP, TM_PERSIST_PROP, TM_PERSIST_CIRC)

NP, SP, PP, NPP, PC = TM_NONPERSIST, TM_SEMIPERSIST, TM_PERSIST_PROP, TM_PERSIST_NONPROP, TM_PERSIST_CIRC

CASES = [
    # --- non-persistent, the many phrasings -------------------------------------
    ("transmitted in a non-persistent manner by aphids", NP),
    ("transmitted by aphids in a non-persistent manner", NP),
    ("transmitted by aphids in a non-persistent way", NP),
    ("PVA is transmitted by aphids in a non\u2010persistent manner", NP),
    ("CTLV is transmitted by aphids in a non\u2010persistent way", NP),
    ("a non-persistent virus", NP),
    ("nonpersistent transmission", NP),
    ("JGMV is a non-persistently aphid-borne virus", NP),
    ("ARTHROPOD-BORNE, NON-PERSISTENTLY TRANSMITTED", NP),
    ("a stylet-borne virus transmitted by aphids", NP),
    # --- semi-persistent --------------------------------------------------------
    ("semi-persistent transmission", SP),
    ("non-circulative, semi-persistent transmission", SP),
    ("semipersistent transmission by Bemisia tabaci", SP),
    ("non\u2010circulative, semi\u2010persistent transmission", SP),
    # --- circulative persistent ------------------------------------------------
    ("circulative, non-propagative transmission", NPP),
    ("circulative, non\u2010propagative transmission", NPP),
    ("circulative, propagative transmission", PP),
    # 'persistent propagative' with no 'circulative' (SRBSDV / RYSV / MYSV phrasing)
    ("transmitted by the white-backed planthopper S. furcifera in a persistent "
     "propagative manner", PP),
    ("a persistently propagative virus", PP),
    ("propagative and persistent in the planthopper", PP),
    # --- persistent with no circulative qualifier ------------------------------
    ("MDV is transmitted by aphid vector in a persistent manner", PC),
    ("transmitted in a persistent manner by the leafhopper Cicadulina chinai", PC),
    ("the virus is persistently transmitted by whiteflies", PC),
    # --- MUST return '' : nematode retention is not a stylet frame -------------
    ("ArMV and BRSV are soil-borne viruses that are non-persistently transmitted "
     "by root-feeding nematodes from the genera Xiphinema and Longidorus", ""),
    ("BRSV is a soil-borne virus that is non-persistently transmitted by the "
     "root-feeding nematode Longidorus elongatus", ""),
    ("TRSV and ToRSV are both transmitted non-persistently by ectoparasitic dagger "
     "nematode vectors of the Xiphinema americanum group", ""),
    ("transmitted by Xiphinema diversicaudatum in a persistent manner", ""),
    # --- MUST return '' : persistence that is not transmission -----------------
    ("the virus persisted in the seed for 3 years", ""),
    ("persistently infected plants showed mosaic symptoms", ""),
    ("seed persistence of the virus was high", ""),
    # --- MUST return '' : generic persistent transmission (no mode detail) -----
    ("persistent transmission was observed", ""),
    # --- MUST return a mode : fungal zoospore acquisition is non-persistent ----
    ("BBSV is transmitted in a non-persistent manner by zoospores of Olpidium brassicae", NP),
    ("transmitted in vitro by Polymyxa graminis", ""),
]


def main() -> int:
    ok = 0
    for sent, exp in CASES:
        got = mode_from(sent)
        good = got == exp
        ok += good
        print("  %s %-74s -> %r%s" % (
            "PASS" if good else "FAIL", sent[:74], got,
            "" if good else "   expected %r" % (exp,)))
    print("\n  %d/%d" % (ok, len(CASES)))
    return 0 if ok == len(CASES) else 1


if __name__ == "__main__":
    raise SystemExit(main())
