# -*- coding: utf-8 -*-
"""Calibrated scoring of predicted RNA PDB vs BPfold pairs.

Threshold is data-driven: t = 2.0 x median(C4'/C1' distance between consecutive residues),
so structures are compared on their own geometric scale (DRfold2 e2e output is coarse-grained
and compressed relative to all-atom models).
"""
import sys, math, json
import numpy as np

PREF = ["C1'", "C4'", "N1", "N9", "P"]

def parse(path):
    per = {}
    for line in open(path):
        if not line.startswith("ATOM"):
            continue
        name = line[12:16].strip(); res = int(line[22:26])
        per.setdefault(name, {})[res] = (float(line[30:38]), float(line[38:46]), float(line[46:54]))
    for p in PREF:
        if p in per and len(per[p]) > 20:
            return per[p], p
    return {}, "none"

def main(pdb, pairs_json, label):
    atoms, an = parse(pdb)
    if not atoms:
        print("NO_ATOMS", pdb); return
    res = sorted(atoms)
    coords = np.array([atoms[r] for r in res])
    seqd = np.linalg.norm(coords[1:] - coords[:-1], axis=1)
    med = float(np.median(seqd))
    thr = 2.0 * med
    rg = float(np.sqrt(((coords - coords.mean(0)) ** 2).sum(1).mean()))
    ev = np.sort(np.linalg.eigvalsh(np.cov((coords - coords.mean(0)).T)))[::-1]
    ar = float(math.sqrt(ev[0] / max(ev[2], 1e-6)))
    pred = set()
    for i in range(len(res)):
        for j in range(i + 4, len(res)):
            if np.linalg.norm(coords[i] - coords[j]) <= thr:
                pred.add((res[i], res[j]))
    ref = {(a + 1, b + 1) for a, b in json.load(open(pairs_json))}
    inter = pred & ref
    print(json.dumps({
        "label": label, "pdb": pdb.split("/")[-1], "atom": an, "n_res": len(res),
        "seq_dist_median": round(med, 2), "pair_threshold": round(thr, 2),
        "rg": round(rg, 1), "aspect": round(ar, 2),
        "pred_pairs": len(pred), "ref_pairs": len(ref), "recovered": len(inter),
        "precision": round(len(inter) / max(len(pred), 1), 3),
        "recall": round(len(inter) / max(len(ref), 1), 3),
    }))

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "")
