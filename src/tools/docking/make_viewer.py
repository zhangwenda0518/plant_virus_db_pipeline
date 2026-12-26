#!/usr/bin/env python3
"""生成 3Dmol.js 交互式对接查看器 viewer.html(单文件, 浏览器打开即用).

用法:
    venv/Scripts/python.exe make_viewer.py \
        --receptor D:/acdrun/rec_7XCD/rec.pdb \
        --pose-dir D:/acdrun/batch_7XCD \
        --name CID44472893 --label "F27" --score -7.45 \
        --out D:/acdrun/figs_7XCD
"""
import argparse, json, math
from pathlib import Path

STD_AA = {'ALA', 'ARG', 'ASN', 'ASP', 'CYS', 'GLN', 'GLU', 'GLY', 'HIS', 'ILE',
          'LEU', 'LYS', 'MET', 'PHE', 'PRO', 'SER', 'THR', 'TRP', 'TYR', 'VAL'}
ARO_RING_ATOMS = {
    'PHE': ('CG', 'CD1', 'CD2', 'CE1', 'CE2', 'CZ'),
    'TYR': ('CG', 'CD1', 'CD2', 'CE1', 'CE2', 'CZ'),
    'TRP': ('CD2', 'CE3', 'CZ2', 'CH2', 'CZ3', 'NE1'),
    'HIS': ('CG', 'ND1', 'CD2', 'CE1', 'NE2'),
}
POS_ATOMS = {'LYS': ('NZ',), 'ARG': ('NE', 'NH1', 'NH2'), 'HIS': ('ND1', 'NE2')}
NEG_ATOMS = {'ASP': ('OD1', 'OD2'), 'GLU': ('OE1', 'OE2')}
DONORS = {'N', 'O', 'S'}
TYPE_ORDER = ('ionic', 'hbond', 'pi', 'hydrophobic')


def _read_pdb_atoms(text):
    atoms = []
    for ln in text.splitlines():
        if not ln.startswith(('ATOM  ', 'HETATM')):
            continue
        try:
            xyz = (float(ln[30:38]), float(ln[38:46]), float(ln[46:54]))
        except ValueError:
            continue
        elem = ln[76:78].strip().upper() or ln[12:16].strip()[:1].upper()
        atoms.append(dict(elem=elem, name=ln[12:16].strip(), resname=ln[17:20].strip(),
                          chain=(ln[21].strip() or 'A'), resid=ln[22:26].strip(), xyz=xyz))
    return atoms


def _centroid(pts):
    n = len(pts) or 1
    return tuple(sum(p[i] for p in pts) / n for i in range(3))


def _dist(a, b):
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))


def compute_interactions(mols, rec_text):
    """Per-pose contacts, same thresholds/rules as server_deploy/app.py::_interactions_for_pose."""
    from rdkit import Chem
    rec = [a for a in _read_pdb_atoms(rec_text)
           if a['resname'].upper() in STD_AA and a['elem'] != 'H']
    residues = {}
    for a in rec:
        key = (a['chain'], a['resid'], a['resname'])
        e = residues.setdefault(key, dict(atoms=[], byname={}))
        e['atoms'].append(a)
        e['byname'].setdefault(a['name'], a['xyz'])
    rec_rings = {}
    for key, e in residues.items():
        names = ARO_RING_ATOMS.get(key[2])
        if names and all(n in e['byname'] for n in names):
            rec_rings[key] = _centroid([e['byname'][n] for n in names])
    ca = {k: (e['byname'].get('CA') or e['atoms'][0]['xyz']) for k, e in residues.items()}

    out = {}
    for pose_idx, mol0 in enumerate(mols):
        mol = Chem.Mol(mol0)
        try:
            Chem.SanitizeMol(mol, catchErrors=True)
            mol = Chem.RemoveHs(mol, sanitize=False)
            Chem.SanitizeMol(mol, catchErrors=True)
        except Exception:
            pass
        conf = mol.GetConformer()
        lig = []
        for i in range(mol.GetNumAtoms()):
            a = mol.GetAtomWithIdx(i)
            if a.GetSymbol().upper() == 'H':
                continue
            p = conf.GetAtomPosition(i)
            lig.append((a.GetSymbol().upper(), i, (p.x, p.y, p.z)))
        if not lig:
            out[str(pose_idx)] = dict(pose_index=pose_idx, ligand_center=[0, 0, 0], contacts=[],
                                      residues=[], counts={t: 0 for t in TYPE_ORDER}, n_residues=0)
            continue
        lig_center = _centroid([x[2] for x in lig])
        lig_rings = []
        try:
            for ring in mol.GetRingInfo().AtomRings():
                if len(ring) >= 5 and all(mol.GetAtomWithIdx(i).GetIsAromatic() for i in ring):
                    pts = [conf.GetAtomPosition(i) for i in ring]
                    lig_rings.append(_centroid([(p.x, p.y, p.z) for p in pts]))
        except Exception:
            lig_rings = []

        contacts = []
        for key, e in residues.items():
            chain, resid, resname = key
            best = {}
            charged = POS_ATOMS.get(resname, ()) + NEG_ATOMS.get(resname, ())
            for le, li, lp in lig:
                for ra in e['atoms']:
                    dd = _dist(lp, ra['xyz'])
                    if dd > 4.6:
                        continue
                    typ = None
                    if le in DONORS and dd <= 4.0 and ra['name'] in charged:
                        typ = 'ionic'
                    elif le in DONORS and ra['elem'] in DONORS and dd <= 3.5:
                        typ = 'hbond'
                    elif le == 'C' and ra['elem'] == 'C' and dd <= 4.2:
                        typ = 'hydrophobic'
                    if typ and (typ not in best or dd < best[typ][0]):
                        best[typ] = (dd, ra['name'], li, lp, ra['xyz'])
            if key in rec_rings:
                for lr in lig_rings:
                    dd = _dist(rec_rings[key], lr)
                    if dd <= 5.5 and ('pi' not in best or dd < best['pi'][0]):
                        best['pi'] = (dd, 'ring', -1, lr, rec_rings[key])
            for typ, (dd, an, li, lp, rp) in best.items():
                contacts.append(dict(
                    resname=resname, chain=chain, resid=resid, type=typ,
                    distance=round(dd, 2), rec_atom=an, lig_atom=li,
                    rec_xyz=[round(v, 2) for v in rp], lig_xyz=[round(v, 2) for v in lp],
                    ca_xyz=[round(v, 2) for v in ca[key]]))

        order = {t: i for i, t in enumerate(TYPE_ORDER)}
        grouped = {}
        for c in contacts:
            grouped.setdefault((c['chain'], c['resid'], c['resname']), []).append(c)
        res_out = []
        for key, cs in grouped.items():
            res_out.append(dict(
                resname=key[2], chain=key[0], resid=key[1],
                types=sorted({c['type'] for c in cs}, key=order.get),
                min_distance=min(c['distance'] for c in cs),
                ca_xyz=[round(v, 2) for v in ca[key]]))
        res_out.sort(key=lambda r: r['min_distance'])
        counts = {t: sum(1 for c in contacts if c['type'] == t) for t in TYPE_ORDER}
        out[str(pose_idx)] = dict(
            pose_index=pose_idx, ligand_center=[round(v, 2) for v in lig_center],
            contacts=contacts, residues=res_out, counts=counts, n_residues=len(res_out))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--receptor', required=True)
    ap.add_argument('--pose-dir', required=True)
    ap.add_argument('--name', required=True, help='榜首化合物 dock_name (如 CID44472893)')
    ap.add_argument('--label', default='', help='显示用化合物名')
    ap.add_argument('--score', required=True, type=float)
    ap.add_argument('--out', required=True, help='输出目录(必须 ASCII 路径)')
    ap.add_argument('--tag', default='', help='显示用受体标签(默认取受体文件名)')
    ap.add_argument('--protein', default='', help='受体/蛋白全名(可选, 显示在标题后)')
    args = ap.parse_args()
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)

    from rdkit import Chem
    pose_sdf = Path(args.pose_dir) / args.name / (args.name + '_pv_ready.sdf')
    if not pose_sdf.exists():
        raise SystemExit('pose SDF missing: ' + str(pose_sdf))
    supp = Chem.SDMolSupplier(str(pose_sdf))
    mols = [m for m in supp if m is not None]
    if not mols:
        raise SystemExit('no readable poses in ' + str(pose_sdf))
    poses = {str(i): Chem.MolToMolBlock(m) for i, m in enumerate(mols)}

    rec_text = Path(args.receptor).read_text()
    interactions = compute_interactions(mols, rec_text)
    tpl = Path(__file__).with_name('viewer_template.html').read_text(encoding='utf-8')
    html_doc = (tpl.replace('@@REC@@', json.dumps(rec_text))
                   .replace('@@POSES@@', json.dumps(poses))
                   .replace('@@INTERACTIONS@@', json.dumps(interactions, ensure_ascii=False))
                   .replace('@@TAG@@', args.tag or Path(args.receptor).stem)
                   .replace('@@PROTEIN@@', (' · ' + args.protein) if args.protein else '')
                   .replace('@@LIG@@', args.label or args.name)
                   .replace('@@SCORE@@', ('%.2f' % args.score)))
    p = out / 'viewer.html'
    p.write_text(html_doc, encoding='utf-8')
    n_inter = sum(v.get('n_residues', 0) for v in interactions.values())
    print('[ok] ' + str(p) + '  (' + str(len(mols)) + ' poses, '
          + str(n_inter) + ' residue contacts across poses)')

if __name__ == '__main__':
    main()
