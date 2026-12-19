#!/usr/bin/env python3
"""批量 AF3 cif -> PDB（Modeller 输入）。用法: python cif2pdb.py <templates_dir> <out_dir>"""
import sys, os, glob
import gemmi
src, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
n = 0
for cif in sorted(glob.glob(os.path.join(src, "*.cif"))):
    acc = os.path.splitext(os.path.basename(cif))[0]
    dst = os.path.join(out, acc + ".pdb")
    if os.path.exists(dst):
        continue
    st = gemmi.read_structure(cif)
    st.setup_entities()
    st.remove_alternative_conformations()
    st.remove_hydrogens()
    st.write_pdb(dst)
    n += 1
    if n % 500 == 0:
        print(f"{n} converted", flush=True)
print(f"DONE {n} cif->pdb")
