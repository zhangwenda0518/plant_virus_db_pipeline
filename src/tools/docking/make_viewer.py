#!/usr/bin/env python3
"""生成 3Dmol.js 交互式对接查看器 viewer.html(单文件, 浏览器打开即用).

用法:
    venv/Scripts/python.exe make_viewer.py \
        --receptor D:/acdrun/rec_7XCD/rec.pdb \
        --pose-dir D:/acdrun/batch_7XCD \
        --name CID44472893 --label "F27" --score -7.45 \
        --out D:/acdrun/figs_7XCD
"""
import argparse, csv, json
from pathlib import Path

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
    tpl = Path(__file__).with_name('viewer_template.html').read_text(encoding='utf-8')
    html_doc = (tpl.replace('@@REC@@', json.dumps(rec_text))
                   .replace('@@POSES@@', json.dumps(poses))
                   .replace('@@TAG@@', args.tag or Path(args.receptor).stem)
                   .replace('@@PROTEIN@@', (' · ' + args.protein) if args.protein else '')
                   .replace('@@LIG@@', args.label or args.name)
                   .replace('@@SCORE@@', ('%.2f' % args.score)))
    p = out / 'viewer.html'
    p.write_text(html_doc, encoding='utf-8')
    print('[ok] ' + str(p) + '  (' + str(len(mols)) + ' poses switchable)')

if __name__ == '__main__':
    main()
