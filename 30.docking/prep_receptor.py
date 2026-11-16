#!/usr/bin/env python3
"""预处理病毒蛋白结构供 ACD/Meeko 使用: CIF→PDB 清洗 + 盲对接盒子计算.

用法:
    python -I prep_receptor.py <structure.cif|pdb> [--out out.pdb]

输出:
    - 清洗后的 PDB(只含标准氨基酸, 供 acd dock --receptor)
    - stdout 打印 CENTER/SIZE(盲对接盒子, 供 --center manual 参数)
"""
import sys
import numpy as np
import gemmi

STD_AA = {
    'ALA','ARG','ASN','ASP','CYS','GLN','GLU','GLY','HIS','ILE',
    'LEU','LYS','MET','PHE','PRO','SER','THR','TRP','TYR','VAL',
}

def main():
    src = sys.argv[1]
    out = sys.argv[sys.argv.index('--out') + 1] if '--out' in sys.argv else None
    st = gemmi.read_structure(src)
    st.setup_entities()
    pdb_text = st.make_pdb_string()

    # 文本层过滤: 只保留标准氨基酸的 ATOM 行(剔除 MSE/SEP/金属/配体/水),
    # 否则 Open Babel Gasteiger 电荷遇到 Se 等元素会把整条链转成空 PDBQT
    keep_lines = []
    positions = []
    for line in pdb_text.splitlines(keepends=True):
        tag = line[:6].strip()
        if tag not in ('ATOM', 'HETATM'):
            if line.startswith(('CRYST1', 'END')):
                continue
            keep_lines.append(line)
            continue
        resname = line[17:20].strip().upper()
        if resname in STD_AA:
            keep_lines.append(line)
            x = float(line[30:38]); y = float(line[38:46]); z = float(line[46:54])
            positions.append((x, y, z))

    arr = np.asarray(positions)
    center = (arr.min(0) + arr.max(0)) / 2.0
    size = (arr.max(0) - arr.min(0)) + 8.0  # 4 Å padding per side, 与 ACD 同公式

    if out:
        with open(out, 'w') as f:
            f.write(''.join(keep_lines))
        print(f"WROTE {out} ({sum(1 for l in keep_lines if l[:6].strip() in ('ATOM','HETATM'))} atoms)")
    print(f"CENTER {center[0]:.1f} {center[1]:.1f} {center[2]:.1f}")
    print(f"SIZE {size[0]:.0f} {size[1]:.0f} {size[2]:.0f}")

if __name__ == '__main__':
    main()
