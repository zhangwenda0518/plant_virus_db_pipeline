import sys, os
import numpy as np

p = sys.argv[1]
A = []
for line in open(p):
    if line.startswith("ATOM"):
        A.append((
            line[12:16].strip(), line[17:20].strip(), int(line[22:26]), line[26],
            np.array([float(line[30:38]), float(line[38:46]), float(line[46:54])])
        ))

print(f"file: {os.path.basename(p)}")
print(f"ATOM records      : {len(A)}")
print(f"residues           : {len(set((a[2], a[3]) for a in A))}")
print(f"chain(s)           : {sorted(set(a[3] for a in A))}")
res = sorted(set(a[2] for a in A))
print(f"residue index range: {res[0]}..{res[-1]}")

xyz = np.array([a[4] for a in A])

# 1) consecutive P-P (phosphodiester backbone continuity)
P = np.array([a[4] for a in A if a[0] == "P"])
d = np.linalg.norm(np.diff(P, axis=0), axis=1)
print(f"\nbackbone P-P consecutive distance (expect ~5.9-6.2 A):")
print(f"  n={len(d)}  mean={d.mean():.2f}  sd={d.std():.2f}  min={d.min():.2f}  max={d.max():.2f}")

# 2) intra-residue bonded pairs (typical covalent 1.2-1.6 A)
bonds = [("C1'", "C2'"), ("C2'", "C3'"), ("C3'", "C4'"), ("C4'", "C5'"), ("C5'", "P"),
         ("C1'", "N1"), ("C1'", "N9"), ("C4'", "O4'"), ("C3'", "O3'")]
by_res = {}
for at, rn, ins, ch, c in A:
    by_res.setdefault((rn, ins), {})[at] = c
vals = {b: [] for b in bonds}
for k, ats in by_res.items():
    for a1, a2 in bonds:
        if a1 in ats and a2 in ats:
            vals[(a1, a2)].append(np.linalg.norm(ats[a1] - ats[a2]))
print("\nintra-nucleotide bond lengths (expect 1.2-1.7 A):")
for b, v in vals.items():
    if v:
        v = np.array(v)
        flag = "" if (1.15 < v.mean() < 1.75) else "  <-- CHECK"
        print(f"  {b[0]:>4}-{b[1]:<3} n={len(v):4d} mean={v.mean():.3f} sd={v.std():.3f} min={v.min():.3f} max={v.max():.3f}{flag}")

# 3) heavy-atom clash count (< 1.0 A between non-bonded atoms in different residues)
resid = np.array([a[2] for a in A])
clash = 0
step = 400
for i in range(0, len(A), step):
    blk = xyz[i:i + step]
    dd = np.linalg.norm(blk[:, None, :] - xyz[None, :, :], axis=-1)
    rr = resid[i:i + step]
    mask = (np.abs(resid[None, :] - rr[:, None]) >= 2) & (dd < 1.0)
    clash += int(mask.sum())
print(f"\nsevere clashes (non-adjacent atoms < 1.0 A): {clash}")
print(f"bbox: {xyz.min(axis=0).round(1)} .. {xyz.max(axis=0).round(1)}  (extent {np.round(xyz.max(axis=0)-xyz.min(axis=0),1)})")
