#!/usr/bin/env python3
"""DS-style 2D interaction diagram (ligand centered, radial residue bubbles)."""
import argparse
import math
from io import BytesIO
from pathlib import Path

import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Ellipse
from matplotlib.lines import Line2D
from PIL import Image
from rdkit import Chem
from rdkit.Chem import AllChem
from rdkit.Chem.Draw import rdMolDraw2D

COLORS = {'hydrophobic': ('#9fd49f', '-'),
          'hbond': ('#2fb344', '--'),
          'pi': ('#e8a33d', '--'),
          'ionic': ('#c241c2', '--')}
LABELS = {'hydrophobic': 'Hydrophobic', 'hbond': 'H-bond',
          'pi': 'Pi-stacking', 'ionic': 'Ionic'}

def parse_pdb_atoms(path):
    atoms = []
    for ln in open(path, encoding='utf-8'):
        if not ln.startswith(('ATOM', 'HETATM')):
            continue
        elem = ln[76:78].strip().upper() or ln[12:16].strip()[0].upper()
        atoms.append(dict(elem=elem, name=ln[12:16].strip(),
                          resname=ln[17:20].strip(),
                          chain=ln[21].strip() or 'A',
                          resid=ln[22:26].strip(),
                          pos=np.array([float(ln[30:38]), float(ln[38:46]), float(ln[46:54])])))
    return atoms

def ligand_heavy(lig_mol):
    conf = lig_mol.GetConformer()
    return [(a.GetSymbol(), i,
             np.array([conf.GetAtomPosition(i).x, conf.GetAtomPosition(i).y, conf.GetAtomPosition(i).z]))
            for i, a in enumerate(lig_mol.GetAtoms())]

CHARGE = {'LYS': {'NZ'}, 'ARG': {'NE', 'NH1', 'NH2'}, 'HIS': {'ND1', 'NE2'},
          'ASP': {'OD1', 'OD2'}, 'GLU': {'OE1', 'OE2'}}


def classify(lig_mol, rec_atoms):
    conf = lig_mol.GetConformer()
    lig = []
    for i in range(lig_mol.GetNumAtoms()):
        a = lig_mol.GetAtomWithIdx(i)
        p = conf.GetAtomPosition(i)
        lig.append((a.GetSymbol(), i, np.array([p.x, p.y, p.z])))
    DON = ('N', 'O', 'S')
    res = {}
    for r in rec_atoms:
        key = r['chain'] + ':' + r['resname'] + r['resid']
        e = res.setdefault(key, dict(resname=r['resname'], chain=r['chain'],
                                     resid=r['resid'], atoms=[]))
        e['atoms'].append((r['elem'], r['name'], r['pos']))
    out = {}
    for key, e in res.items():
        types = set()
        dmin, anchor = 9e9, None
        charged = CHARGE.get(e['resname'], set())
        for le, li, lp in lig:
            if le == 'H':
                continue
            for re_, rn, rp in e['atoms']:
                d = float(np.linalg.norm(lp - rp))
                if d > 4.5:
                    continue
                if d < dmin:
                    dmin, anchor = d, li
                if le in DON and d <= 4.0 and rn in charged:
                    types.add('ionic')
                elif le in DON and re_ in DON and d <= 3.5:
                    types.add('hbond')
                elif le == 'C' and re_ == 'C' and d <= 4.2:
                    types.add('hydrophobic')
        out[key] = dict(resname=e['resname'], chain=e['chain'], resid=e['resid'],
                        types=types, anchor=anchor, dmin=dmin)
    return out

def aromatic_rings_rec(rec_atoms):
    ARO = {'PHE': ['CG', 'CD1', 'CD2', 'CE1', 'CE2', 'CZ'],
           'TYR': ['CG', 'CD1', 'CD2', 'CE1', 'CE2', 'CZ'],
           'TRP': ['CD2', 'CE3', 'CZ2', 'CH2', 'CZ3', 'NE1'],
           'HIS': ['CG', 'ND1', 'CD2', 'CE1', 'NE2']}
    byres = {}
    for r in rec_atoms:
        key = r['chain'] + ':' + r['resname'] + r['resid']
        byres.setdefault(key, {})[r['name']] = r['pos']
    rings = {}
    for key, byname in byres.items():
        rn = key.split(':')[1][:3]
        names = ARO.get(rn)
        if not names:
            continue
        if all(n in byname for n in names):
            rings[key] = np.mean([byname[n] for n in names], axis=0)
    return rings

def draw_ligand(ax, mol, pts):
    """matplotlib 直接画配体 2D 结构(键线 + 杂原子标签), 与气泡同坐标系."""
    for b in mol.GetBonds():
        i, j = b.GetBeginAtomIdx(), b.GetEndAtomIdx()
        p, q = pts[i], pts[j]
        ax.plot([p[0], q[0]], [p[1], q[1]], color='#222222', lw=2.2,
                solid_capstyle='round', zorder=2)
        if b.GetBondTypeAsDouble() == 2.0:
            d = q - p
            L = np.linalg.norm(d) or 1.0
            perp = np.array([-d[1], d[0]]) / L * 0.16
            ax.plot([p[0]+perp[0], q[0]+perp[0]], [p[1]+perp[1], q[1]+perp[1]],
                    color='#222222', lw=1.8, solid_capstyle='round', zorder=2)
    for a in mol.GetAtoms():
        sym = a.GetSymbol()
        if sym == 'C':
            continue
        col = {'N': '#1f6feb', 'O': '#d93a3a', 'S': '#b8860b'}.get(sym, '#222222')
        ax.text(pts[a.GetIdx()][0], pts[a.GetIdx()][1], sym,
                ha='center', va='center', fontsize=12, color=col, zorder=3,
                bbox=dict(facecolor='white', edgecolor='none', pad=1.2))

def build(mol, contacts, rec_rings, title, out):
    # pi-stacking: aromatic residue, close contact
    for key, c in contacts.items():
        if c['types'] or c['resname'] not in ('PHE', 'TYR', 'TRP', 'HIS'):
            continue
        if key in rec_rings and c['dmin'] < 6.0:
            c['types'].add('pi')
    for c in contacts.values():
        c['dom'] = None
        if c['types']:
            order = ['ionic', 'hbond', 'pi', 'hydrophobic']
            c['dom'] = sorted(c['types'], key=order.index)[0]
    contacts = {k: v for k, v in contacts.items() if v['dom']}
    if not contacts:
        raise SystemExit('no contacts detected')
    mol = Chem.RemoveHs(mol, sanitize=False)
    AllChem.Compute2DCoords(mol)
    conf2d = mol.GetConformer()
    pts = np.array([[conf2d.GetAtomPosition(i).x, conf2d.GetAtomPosition(i).y]
                    for i in range(mol.GetNumAtoms())])
    bc = (pts.min(0) + pts.max(0)) / 2
    half = 11.5
    BW, BH = 3.0, 1.25          # 气泡椭圆尺寸(数据坐标)
    fig, ax = plt.subplots(figsize=(10, 9), dpi=150)
    draw_ligand(ax, mol, pts)
    ax.set_xlim(bc[0] - half, bc[0] + half)
    ax.set_ylim(bc[1] - half, bc[1] + half)
    ax.axis('off')
    # 先按“锚点向外”计算理想位置，再在缩放坐标里做排斥 + 边界夹取，
    # 保证气泡完整落在坐标框内且互不压字(包括同一锚点上的多个残基)。
    keys = [k for k, c in contacts.items()
            if c['anchor'] is not None and c['anchor'] < len(pts)]
    desired = {}
    for key in keys:
        c = contacts[key]
        p2d = pts[c['anchor']]
        dv = p2d - bc
        nn = np.linalg.norm(dv) or 1.0
        desired[key] = p2d + dv / nn * 3.4
    sx, sy = BW + 0.45, BH + 0.28
    lo = np.array([bc[0] - half + BW / 2 + 0.25, bc[1] - half + BH / 2 + 0.25])
    hi = np.array([bc[0] + half - BW / 2 - 0.25, bc[1] + half - BH / 2 - 0.25])
    qlo = np.array([(lo[0] - bc[0]) / sx, (lo[1] - bc[1]) / sy])
    qhi = np.array([(hi[0] - bc[0]) / sx, (hi[1] - bc[1]) / sy])
    qdes = {k: np.array([(desired[k][0] - bc[0]) / sx, (desired[k][1] - bc[1]) / sy])
            for k in keys}
    qpos = {k: np.clip(qdes[k], qlo, qhi) for k in keys}
    for _ in range(200):
        moved = False
        for i in range(len(keys)):
            for j in range(i + 1, len(keys)):
                a, b = keys[i], keys[j]
                d = qpos[b] - qpos[a]
                L = np.linalg.norm(d)
                if L < 1.25:
                    if L < 1e-6:   # 同锚点: 给一个确定方向，强制分开
                        ang = i * 2.399 + j * 1.618
                        d = np.array([math.cos(ang), math.sin(ang)])
                        L = 1.0
                    shift = d / L * (1.25 - L) / 2
                    qpos[a] = qpos[a] - shift
                    qpos[b] = qpos[b] + shift
                    moved = True
        for k in keys:
            qpos[k] = np.clip(qpos[k] + (qdes[k] - qpos[k]) * 0.04, qlo, qhi)
        if not moved:
            break
    pos = {k: bc + np.array([qpos[k][0] * sx, qpos[k][1] * sy]) for k in keys}

    for key in keys:
        c = contacts[key]
        p2d = pts[c['anchor']]
        bub = pos[key]
        col, ls = COLORS[c['dom']]
        ax.plot([p2d[0], bub[0]], [p2d[1], bub[1]], ls=ls, lw=1.6, color=col, zorder=1)
        ax.add_patch(Ellipse((bub[0], bub[1]), width=BW, height=BH,
                             facecolor='white', edgecolor=col, lw=2, zorder=3))
        ax.text(bub[0], bub[1], c['resname'] + ' ' + c['resid'],
                ha='center', va='center', fontsize=10, zorder=4)
    handles = [Line2D([0], [0], color=COLORS[t][0], ls=COLORS[t][1], lw=2, label=LABELS[t])
               for t in COLORS]
    ax.legend(handles=handles, loc='lower left', fontsize=9, frameon=False)
    if title:
        ax.set_title(title)
    fig.tight_layout()
    fig.savefig(out, dpi=150)
    print('OK', out)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--receptor', required=True)
    ap.add_argument('--pose-sdf', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--title', default='')
    args = ap.parse_args()
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    supp = Chem.SDMolSupplier(args.pose_sdf, removeHs=False, sanitize=False)
    mol = next(m for m in supp if m is not None)
    Chem.SanitizeMol(mol, catchErrors=True)
    # 关键: 先剔除氢原子, 保证接触分类的原子索引与绘制用的 2D 坐标一致
    mol = Chem.RemoveHs(mol, sanitize=False)
    Chem.SanitizeMol(mol, catchErrors=True)
    rec = parse_pdb_atoms(args.receptor)
    contacts = classify(lig_mol=mol, rec_atoms=rec)
    rec_rings = aromatic_rings_rec(rec)
    build(mol, contacts, rec_rings, args.title, args.out)

if __name__ == '__main__':
    main()
