# -*- coding: utf-8 -*-
"""Pre-compute Morgan fingerprints for compounds that have a PubChem SMILES.

Output: data/site/compound_fp.json
        src/tools/chemistry/data/compound_fp.json

Fingerprint: Morgan, radius 2, 2048 bits (the same setting PVDCDB documents for
its similarity search).  Stored as a hex string so the JSON stays compact.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from rdkit import Chem
from rdkit.Chem import AllChem

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
INDEX = os.path.join(ROOT, "data", "site", "compound_index.json")
OUT_DIR = os.path.join(ROOT, "src/tools/chemistry", "data")
OUT_PATH = os.path.join(OUT_DIR, "compound_fp.json")
PUB_PATH = os.path.join(ROOT, "data", "site", "compound_fp.json")

RADIUS = 2
NBITS = 2048


def main() -> int:
    with open(INDEX, encoding="utf-8") as fh:
        doc = json.load(fh)

    rows, invalid = [], []
    for c in doc.get("compounds") or []:
        smi = c.get("smiles")
        if not smi:
            continue
        mol = Chem.MolFromSmiles(smi)
        if mol is None:
            invalid.append({"compound_id": c.get("compound_id"), "name": c.get("name")})
            continue
        fp = AllChem.GetMorganFingerprintAsBitVect(mol, RADIUS, nBits=NBITS)
        rows.append(
            {
                "compound_id": c.get("compound_id"),
                "name": c.get("name"),
                "pubchem_cid": c.get("pubchem_cid"),
                "formula": c.get("formula"),
                "mw": c.get("mw"),
                "n_viruses": c.get("n_viruses"),
                "fp_bits": fp.ToBitString(),
            }
        )

    out = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "method": f"Morgan radius {RADIUS}, {NBITS} bits, RDKit",
        "n_fingerprints": len(rows),
        "invalid_smiles": invalid,
        "compounds": rows,
    }
    for path, compact in ((OUT_PATH, False), (PUB_PATH, True)):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=None if compact else 1,
                      separators=(",", ":") if compact else None)
        os.replace(tmp, path)
    print(f"fingerprints={len(rows)} invalid={len(invalid)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
