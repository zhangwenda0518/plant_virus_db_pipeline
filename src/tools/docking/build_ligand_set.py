#!/usr/bin/env python3
"""从 src/tools/chemistry 化合物库生成对接用 .smi 配体集 + 元数据映射表.

数据源:
    src/tools/chemistry/data/compound_chem.json           化合物 → SMILES/分子性质(PubChem)
    src/tools/chemistry/data/compound_activity_fulltext.json  化合物-病毒活性证据行

输出 (写入 docking_inputs/):
    antiviral_compounds.smi       SMILES compound_id 每行一条(供 acd batch --ligands)
    compound_metadata.tsv         compound_id → 名称/SMILES/CID/关联病毒/活性证据数

过滤规则(对接可行性):
    - SMILES 存在且 PubChem 解析成功
    - MW <= 650, 可旋转键 <= 15(大分子糖苷类对接不可行, 剔除)
    - 排除聚合物/混合物类条目(status != ok)
"""
import json
import csv
import sys
from pathlib import Path
from rdkit import Chem
from rdkit.Chem import Descriptors, rdMolDescriptors

REPO = Path(__file__).resolve().parent.parent.parent.parent
CHEM = REPO / 'src/tools/chemistry' / 'data'
OUTDIR = Path(__file__).resolve().parent / 'docking_inputs'
MAX_MW = 650.0
MAX_ROTB = 15

def main():
    chem = json.load(open(CHEM / 'compound_chem.json', encoding='utf-8'))['compounds']
    acts = json.load(open(CHEM / 'compound_activity_fulltext.json', encoding='utf-8'))['rows']

    # compound name → 关联病毒集合 与 活性行数
    name2virus = {}
    name2acts = {}
    for r in acts:
        nm = (r.get('compound_name') or '').strip()
        if not nm:
            continue
        name2virus.setdefault(nm, set()).add(r.get('virus') or '')
        name2acts[nm] = name2acts.get(nm, 0) + 1

    OUTDIR.mkdir(exist_ok=True)
    rows, smi_lines = [], []
    skipped = {'no_smiles': 0, 'bad_smiles': 0, 'too_big': 0}
    for name, info in chem.items():
        if info.get('status') != 'ok' or not info.get('smiles'):
            skipped['no_smiles'] += 1
            continue
        mol = Chem.MolFromSmiles(info['smiles'])
        if mol is None:
            skipped['bad_smiles'] += 1
            continue
        mw = Descriptors.MolWt(mol)
        rotb = rdMolDescriptors.CalcNumRotatableBonds(mol)
        if mw > MAX_MW or rotb > MAX_ROTB:
            skipped['too_big'] += 1
            continue
        cid = info.get('pubchem_cid') or ''
        rows.append({
            'compound_id': info.get('name') or name,
            'compound_name': name,
            'smiles': Chem.MolToSmiles(mol),
            'pubchem_cid': cid,
            'mw': round(mw, 1),
            'rotb': rotb,
            'hbd': info.get('hbd', ''),
            'hba': info.get('hba', ''),
            'xlogp': info.get('xlogp', ''),
            'n_activity_rows': name2acts.get(name, 0),
            'viruses': '; '.join(sorted(v for v in name2virus.get(name, set()) if v)),
        })
        # .smi 名字必须 ASCII 安全 → 用 PubChem CID, 无 CID 则用序号
        safe = f"CID{cid}" if cid else f"CMP{len(rows):05d}"
        smi_lines.append(f"{Chem.MolToSmiles(mol)} {safe}")

    rows.sort(key=lambda r: -r['n_activity_rows'])
    # 重建 smi 顺序与行号一致: 用活动证据数排序后再写
    smi_lines = []
    id_map = {}
    for i, r in enumerate(rows, 1):
        cid = r['pubchem_cid']
        safe = f"CID{cid}" if cid else f"CMP{i:05d}"
        id_map[r['compound_name']] = safe
        r['dock_name'] = safe
        smi_lines.append(f"{r['smiles']} {safe}")

    with open(OUTDIR / 'antiviral_compounds.smi', 'w', encoding='utf-8') as f:
        f.write('\n'.join(smi_lines) + '\n')
    with open(OUTDIR / 'compound_metadata.tsv', 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()), delimiter='\t')
        w.writeheader()
        w.writerows(rows)

    print(f"docking-ready compounds: {len(rows)}")
    print(f"skipped: {skipped}")
    print(f"wrote {OUTDIR / 'antiviral_compounds.smi'}")

if __name__ == '__main__':
    main()
