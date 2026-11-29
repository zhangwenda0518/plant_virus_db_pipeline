#!/usr/bin/env python
"""Fallback: build a coarse 3D model directly from Zfold predicted distance distributions.

Zfold's predict.py outputs per-atom-pair distance probability maps (38 bins, 3.5..39.5 A).
The official fold.py refines them with PyRosetta. On a heavily oversubscribed CPU host
(load ~45 on 16 cores) that refinement can take hours. This script performs a fast
GPU distance-geometry embedding instead, using the same restraints, and writes a
coarse PDB (5 atoms/residue: P, C1', C3', C4, N1).

This is NOT the official Rosetta-refined model; it is a restraint-consistent coarse model.
"""
import sys
import numpy as np
import torch

npz_path, fa_path, out_pdb = sys.argv[1], sys.argv[2], sys.argv[3]
seq = "".join(l.strip() for l in open(fa_path) if not l.startswith(">")).upper().replace("T", "U")
L = len(seq)
d = np.load(npz_path, allow_pickle=True)
dist = d["distance"].item()
ATOMS = ["P", "C1'", "C3'", "C4", "N1"]
centers = 3.5 + np.arange(37)  # bins 1..37 -> 3.5..39.5

# expected distance + probability mass per atom pair (bins 1..37)
D, W = {}, {}
for a in ATOMS:
    p = np.asarray(dist[a], dtype=np.float64)  # L,L,38
    q = p[:, :, 1:38]
    mass = q.sum(-1)
    qn = q / np.clip(mass[..., None], 1e-9, None)
    exp = (qn * centers).sum(-1)
    m = (mass > 0.45) & (exp < 30.0)
    D[a] = torch.tensor(exp, dtype=torch.float32)
    W[a] = torch.tensor(m.astype(np.float32))
    print(a, "restraints", int(m.sum()))

dev = "cuda" if torch.cuda.is_available() else "cpu"
D = {k: v.to(dev) for k, v in D.items()}
W = {k: v.to(dev) for k, v in W.items()}


def classical_mds(Dmat):
    A = Dmat.detach().cpu().numpy().astype(np.float64) ** 2
    n = A.shape[0]
    J = np.eye(n) - np.ones((n, n)) / n
    B = -0.5 * J @ A @ J
    w, v = np.linalg.eigh(B)
    idx = np.argsort(w)[::-1][:3]
    w = np.clip(w[idx], 0, None)
    return (v[:, idx] * np.sqrt(w)).astype(np.float32)

# MDS init per atom, then Kabsch-align each atom cloud onto the P cloud (same residue order)
Xnp = {}
Xnp["P"] = classical_mds(D["P"])
ref = Xnp["P"]
for a in ATOMS:
    if a == "P":
        continue
    Y = classical_mds(D[a])
    Xc0, Yc0 = ref - ref.mean(0), Y - Y.mean(0)
    U, S, Vt = np.linalg.svd(Xc0.T @ Yc0)
    dsign = np.sign(np.linalg.det(U @ Vt))
    R = U @ np.diag([1, 1, dsign]) @ Vt
    Xnp[a] = (Yc0 @ R.T + ref.mean(0)).astype(np.float32)

X = {a: torch.tensor(Xnp[a], device=dev).requires_grad_(True) for a in ATOMS}
iu = torch.triu_indices(L, L, offset=1).to(dev)
mask_far = (iu[1] - iu[0]) > 2
opt = torch.optim.Adam(list(X.values()), lr=0.05)
INTRA = [("P", "C1'", 4.5), ("P", "C3'", 4.3), ("C3'", "C1'", 4.6),
         ("C1'", "C4", 2.9), ("C1'", "N1", 1.5), ("C4", "N1", 2.3)]
CHAIN = [("P", 5.9), ("C1'", 5.5), ("C3'", 5.9)]
for it in range(401):
    opt.zero_grad()
    loss = 0.0
    for a in ATOMS:
        dij = (X[a][iu[0]] - X[a][iu[1]]).norm(dim=-1) + 1e-6
        w = W[a][iu[0], iu[1]] * mask_far
        loss = loss + (w * (dij - D[a][iu[0], iu[1]]) ** 2).sum() / (w.sum() + 1e-6)
    for a, b, target in INTRA:
        loss = loss + 2.0 * ((X[a] - X[b]).norm(dim=-1) - target).pow(2).mean()
    for a, target in CHAIN:
        loss = loss + 2.0 * ((X[a][1:] - X[a][:-1]).norm(dim=-1) - target).pow(2).mean()
    loss.backward()
    opt.step()
    if it % 100 == 0:
        print("iter", it, "loss", float(loss.detach()), flush=True)

Xc = {a: X[a].detach().cpu().numpy() for a in ATOMS}
res3 = {"A": "A", "C": "C", "G": "G", "U": "U"}.get
with open(out_pdb, "w") as f:
    f.write("REMARK   Zfold restraint embedding (P/C1'/C3'/C4/N1), NOT Rosetta-refined\n")
    serial = 0
    for i in range(L):
        rn = res3(seq[i], "N")
        for a in ATOMS:
            x, y, z = Xc[a][i]
            serial += 1
            an = a if len(a) == 4 else f" {a:<3s}"
            f.write(f"ATOM  {serial:5d} {an:<4s} {rn:>3s} A{i+1:4d}    "
                    f"{x:8.3f}{y:8.3f}{z:8.3f}  1.00  0.00           {a[0]:>2s}\n")
    f.write("END\n")
print("wrote", out_pdb, "atoms", serial)
