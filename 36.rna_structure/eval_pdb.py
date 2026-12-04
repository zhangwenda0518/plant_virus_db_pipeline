# -*- coding: utf-8 -*-
"""Score a predicted RNA PDB against BPfold high-confidence pairs (no experimental structure needed).
Metrics: C1'-C1' base-pair recovery (dist<=10.5A), Rg, aspect ratio (PCA)."""
import sys, math, json, io
import numpy as np

PREF = ["C1'", "C4'", "N1", "N9", "P"]

def parse_pdb(path):
    per_atom = {}
    with open(path) as f:
        for line in f:
            if not line.startswith("ATOM"):
                continue
            name = line[12:16].strip()
            res = int(line[22:26])
            xyz = (float(line[30:38]), float(line[38:46]), float(line[46:54]))
            per_atom.setdefault(name, {})[res] = xyz
    for pref in PREF:
        if pref in per_atom and len(per_atom[pref]) > 20:
            return per_atom[pref], pref
    return {}, "none"

def main(pdb, pairs_json, label):
    atoms, atom_name = parse_pdb(pdb)
    if not atoms:
        print("NO_ATOMS", pdb); return
    res = sorted(atoms)
    L = max(res)
    coords = np.array([atoms[r] for r in res])
    # Rg
    rg = float(np.sqrt(((coords - coords.mean(0))**2).sum(1).mean()))
    # aspect ratio via PCA
    cov = np.cov((coords - coords.mean(0)).T)
    ev = np.sort(np.linalg.eigvalsh(cov))[::-1]
    ar = float(math.sqrt(ev[0]/max(ev[2], 1e-6)))
    pairs = json.load(io.open(pairs_json))
    pred = set()
    idx = {r: i for i, r in enumerate(res)}
    for i in range(len(res)):
        for j in range(i + 4, len(res)):
            d = np.linalg.norm(coords[i] - coords[j])
            if d <= (10.5 if atom_name == "C1'" else 12.0):
                pred.add((res[i], res[j]))
    ref = {(a + 1, b + 1) for a, b in pairs}  # json 0-based -> 1-based
    inter = pred & ref
    prec = len(inter) / max(len(pred), 1)
    rec = len(inter) / max(len(ref), 1)
    print(json.dumps({"label": label, "pdb": pdb.split("/")[-1], "atom": atom_name, "residues": len(res),
                      "rg": round(rg, 1), "aspect": round(ar, 2),
                      "pred_pairs": len(pred), "ref_pairs": len(ref),
                      "recovered": len(inter), "precision": round(prec, 3), "recall": round(rec, 3)}))

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "")
