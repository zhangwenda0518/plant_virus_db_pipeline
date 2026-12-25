#!/usr/bin/env python3
"""亲和力排名条形图: batch_scores CSV → affinity_ranking.png.

用法:
    venv/Scripts/python.exe make_bar.py \
        --scores results/batch_scores_7XCD.csv \
        --meta docking_inputs/compound_metadata.tsv \
        --out D:/acdrun/figs_7XCD [--top 15]
"""
import argparse, csv
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--scores', required=True)
    ap.add_argument('--meta', default='')
    ap.add_argument('--out', required=True, help='输出目录(必须 ASCII 路径)')
    ap.add_argument('--top', type=int, default=15)
    args = ap.parse_args()
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)

    rows = list(csv.DictReader(open(args.scores, encoding='utf-8')))
    meta = {}
    if args.meta:
        # 同一 CID 可能在化合物库里有别名行(如 Berberine/Ber): 取活性证据最多的一行作正名
        for m in csv.DictReader(open(args.meta, encoding='utf-8'), delimiter='\t'):
            key = m['dock_name']
            old = meta.get(key)
            if old is None or int(m.get('n_activity_rows') or 0) > int(old.get('n_activity_rows') or 0):
                meta[key] = m

    scores = []
    for r in rows:
        sc = float(r['Top Score'])
        nm = r['Name']
        lbl = meta.get(nm, {}).get('compound_name', nm)
        scores.append((sc, nm, lbl))
    scores.sort()
    top = scores[:args.top] if args.top < len(scores) else scores

    labels = [f"{lbl[:24]} · {nm}" for sc, nm, lbl in top]
    vals = [sc for sc, _, _ in top]
    colors = ['#c0392b' if v <= -6.0 else '#e67e22' if v <= -5.0 else '#95a5a6' for v in vals]

    plt.rcParams['font.family'] = 'DejaVu Sans'
    fig, ax = plt.subplots(figsize=(8, 0.45 * len(top) + 1.5))
    ax.barh(labels, vals, color=colors)
    ax.invert_yaxis()
    ax.set_xlabel('Vina affinity (kcal/mol) · more negative = better')
    tag = Path(args.scores).stem.replace('batch_scores_', '')
    ax.set_title(f'Docking affinity ranking · {tag}')
    ax.axvline(-6.0, color='#c0392b', ls=':', lw=1)
    ax.axvline(-5.0, color='#e67e22', ls=':', lw=1)
    fig.tight_layout()
    fig.savefig(out / 'affinity_ranking.png', dpi=200)
    plt.close(fig)
    print(f"[ok] {out/'affinity_ranking.png'} ({len(top)} compounds)")

if __name__ == '__main__':
    main()
