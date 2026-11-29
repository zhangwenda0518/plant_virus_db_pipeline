#!/usr/bin/env python3
"""Summarise MPACT runs for the 42-family plant-virus panels.

Reads the matrices written by MPACT and reports, for every panel x metric:
  * how well same-family pairs separate from different-family pairs (ROC-AUC,
    Youden threshold, balanced accuracy);
  * per-family intra-family range, nearest inter-family value and margin;
  * family monophyly in the NJ / ML trees (when a tree file is available).

Outputs (under --out):
  metric_summary.tsv
  family_separation.tsv
  tree_monophyly.tsv
  summary.json
  auc_heatmap.png
"""
from __future__ import annotations

import argparse
import csv
import json
import os
from collections import defaultdict
from itertools import combinations

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score, roc_curve
from sklearn.exceptions import UndefinedMetricWarning
import warnings

warnings.filterwarnings("ignore", category=UndefinedMetricWarning)

try:
    from Bio import Phylo
except Exception:  # pragma: no cover
    Phylo = None

PANELS = ["cp", "rdrp", "replicase", "rep"]

# metric name -> (subdir template, filename template, higher_is_closer)
METRICS = {
    "identity": ("{panel}_seq/out/needle_dir", "out_ident_matrix.csv", True),
    "similarity": ("{panel}_seq/out/needle_dir", "out_simil_matrix.csv", True),
    "ml_distance": ("{panel}_seq/out/iqtree_dir", "out_mldist_matrix.csv", False),
    "tm_score": ("{panel}_struct/out/TMalign_dir", "out_tmscores_matrix.csv", True),
    "3di": ("{panel}_3di/out/needle3Di_dir", "out_3Di_simil_matrix.csv", True),
}

TREES = {
    "identity": ("{panel}_seq/out/neighbor-joining_dir", "out_ident.tree"),
    "similarity": ("{panel}_seq/out/neighbor-joining_dir", "out_simil.tree"),
    "ml_distance": ("{panel}_seq/out/iqtree_dir", "out.treefile"),
    "tm_score": ("{panel}_struct/out/neighbor-joining_dir", "out_tmscores.tree"),
    "3di": ("{panel}_3di/out/neighbor-joining_dir", "out_3Di.tree"),
}


def load_selection(path: str) -> dict[str, dict]:
    out = {}
    with open(path, encoding="utf-8") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            out[r["label"].strip()] = {
                "family": r["family"].strip(),
                "genus": r["genus"].strip() or "unassigned",
                "pid": r["protein_id"].strip(),
            }
    return out


def load_matrix(path: str) -> pd.DataFrame | None:
    if not os.path.isfile(path):
        return None
    df = pd.read_csv(path, index_col=0)
    df.index = [str(x).strip() for x in df.index]
    df.columns = [str(x).strip() for x in df.columns]
    return df


def pair_table(df: pd.DataFrame, meta: dict[str, dict]) -> pd.DataFrame:
    labels = [x for x in df.index if x in meta]
    rows = []
    for a, b in combinations(labels, 2):
        va, vb = df.loc[a, b], df.loc[b, a]
        val = float(np.nanmean([va, vb]))
        if np.isnan(val):
            continue
        rows.append({
            "a": a, "b": b,
            "family_a": meta[a]["family"], "family_b": meta[b]["family"],
            "genus_a": meta[a]["genus"], "genus_b": meta[b]["genus"],
            "value": val,
            "same_family": int(meta[a]["family"] == meta[b]["family"]),
        })
    return pd.DataFrame(rows)


def auc_and_threshold(values: np.ndarray, labels: np.ndarray, higher_is_closer: bool):
    score = values if higher_is_closer else -values
    auc = roc_auc_score(labels, score)
    fpr, tpr, thresholds = roc_curve(labels, score)
    j = tpr - fpr
    k = int(np.argmax(j))
    thr_score = float(thresholds[k])
    thr = thr_score if higher_is_closer else -thr_score
    pred = values >= thr if higher_is_closer else values <= thr
    tp = int(((pred == 1) & (labels == 1)).sum())
    tn = int(((pred == 0) & (labels == 0)).sum())
    fp = int(((pred == 1) & (labels == 0)).sum())
    fn = int(((pred == 0) & (labels == 1)).sum())
    sens = tp / (tp + fn) if tp + fn else float("nan")
    spec = tn / (tn + fp) if tn + fp else float("nan")
    acc = (tp + tn) / (tp + tn + fp + fn)
    return auc, thr, acc, sens, spec


def top1_family_accuracy(df: pd.DataFrame, meta: dict[str, dict], higher_is_closer: bool) -> float:
    labels = [x for x in df.index if x in meta]
    if len(labels) < 2:
        return float("nan")
    correct = 0
    for a in labels:
        best_b = None
        best_v = None
        for b in labels:
            if b == a:
                continue
            v = float(df.loc[a, b])
            if np.isnan(v):
                continue
            if best_v is None or (v > best_v if higher_is_closer else v < best_v):
                best_v, best_b = v, b
        if best_b is not None and meta[a]["family"] == meta[best_b]["family"]:
            correct += 1
    return correct / len(labels)


def family_stats(pairs: pd.DataFrame, higher_is_closer: bool) -> pd.DataFrame:
    rows = []
    for fam, sub in pairs.groupby("family_a"):
        intra = sub[sub["same_family"] == 1]["value"]
        inter = sub[sub["same_family"] == 0]["value"]
        if len(intra) == 0:
            continue
        if higher_is_closer:
            margin = float(intra.min() - inter.max()) if len(inter) else float("nan")
            nearest_inter = float(inter.max()) if len(inter) else float("nan")
        else:
            margin = float(inter.min() - intra.max()) if len(inter) else float("nan")
            nearest_inter = float(inter.min()) if len(inter) else float("nan")
        # family-vs-nearest-other-family AUC (positive: intra-family pairs,
        # negative: pairs between this family and any other family)
        y = sub["same_family"].values.astype(int)
        s = sub["value"].values if higher_is_closer else -sub["value"].values
        try:
            fam_auc = roc_auc_score(y, s)
        except ValueError:
            fam_auc = float("nan")
        fam_taxa = {*sub[sub["same_family"] == 1]["a"], *sub[sub["same_family"] == 1]["b"]}
        rows.append({
            "family": fam,
            "n_taxa": int(len(fam_taxa)),
            "n_intra_pairs": int(len(intra)),
            "intra_median": float(intra.median()),
            "intra_min": float(intra.min()),
            "intra_max": float(intra.max()),
            "nearest_inter": nearest_inter,
            "margin": margin,
            "overlap": int(margin < 0) if not np.isnan(margin) else None,
            "auc_family": float(fam_auc),
        })
    return pd.DataFrame(rows).sort_values("auc_family", ascending=False)


def tree_monophyly(path: str, meta: dict[str, dict], panel: str, metric: str):
    if Phylo is None or not os.path.isfile(path):
        return []
    try:
        tree = Phylo.read(path, "newick")
    except Exception:
        return []
    terminals = {t.name.strip() for t in tree.get_terminals() if t.name}
    fams = defaultdict(set)
    for lab in terminals:
        if lab in meta:
            fams[meta[lab]["family"]].add(lab)
    rows = []
    all_taxa = {t.name.strip() for t in tree.get_terminals() if t.name}
    for fam, taxa in fams.items():
        if len(taxa) < 2:
            continue
        rooted = False
        unrooted = False
        for clade in tree.find_clades():
            side = {t.name.strip() for t in clade.get_terminals()}
            if side == taxa:
                rooted = True
                unrooted = True
                break
            if all_taxa - side == taxa:
                unrooted = True
        rows.append({
            "panel": panel, "metric": metric, "family": fam,
            "n_taxa": len(taxa), "monophyletic": int(rooted),
            "monophyletic_unrooted": int(unrooted),
        })
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", default="runs")
    ap.add_argument("--panels", default="panels")
    ap.add_argument("--out", default="results")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    summary_rows = []
    fam_rows = []
    tree_rows = []
    all_auc = {}

    for panel in PANELS:
        sel_path = os.path.join(args.panels, panel, "selection.tsv")
        if not os.path.isfile(sel_path):
            continue
        meta = load_selection(sel_path)
        for metric, (subdir, fname, higher) in METRICS.items():
            d = os.path.join(args.runs, subdir.format(panel=panel))
            path = os.path.join(d, fname)
            df = load_matrix(path)
            if df is None:
                continue
            present = [x for x in df.index if x in meta]
            n_fam = len({meta[x]["family"] for x in present})
            n_gen = len({(meta[x]["family"], meta[x]["genus"]) for x in present})
            pairs = pair_table(df, meta)
            if pairs.empty or pairs["same_family"].nunique() < 2:
                continue
            values = pairs["value"].values.astype(float)
            labels = pairs["same_family"].values.astype(int)
            auc, thr, acc, sens, spec = auc_and_threshold(values, labels, higher)
            same = values[labels == 1]
            diff = values[labels == 0]
            summary_rows.append({
                "panel": panel, "metric": metric, "n_taxa": int(df.shape[0]),
                "n_families": n_fam, "n_genera": n_gen,
                "n_pairs": int(len(pairs)), "n_same_family": int(labels.sum()),
                "auc": float(auc), "threshold": float(thr),
                "balanced_accuracy": float(acc),
                "sensitivity": float(sens), "specificity": float(spec),
                "same_median": float(np.median(same)), "same_q1": float(np.quantile(same, .25)),
                "same_q3": float(np.quantile(same, .75)),
                "diff_median": float(np.median(diff)), "diff_q1": float(np.quantile(diff, .25)),
                "diff_q3": float(np.quantile(diff, .75)),
                "intra_min": float(same.min()), "inter_max": float(diff.max()) if higher else float(diff.min()),
                "higher_is_closer": int(higher),
                "top1_family_accuracy": float(top1_family_accuracy(df, meta, higher)),
            })
            all_auc[(panel, metric)] = float(auc)
            fs = family_stats(pairs, higher)
            for r in fs.to_dict("records"):
                r.update({"panel": panel, "metric": metric})
                fam_rows.append(r)
            for r in tree_monophyly(os.path.join(args.runs,
                                                 TREES[metric][0].format(panel=panel),
                                                 TREES[metric][1]),
                                    meta, panel, metric):
                tree_rows.append(r)
            tr = [r for r in tree_rows if r["panel"] == panel and r["metric"] == metric]
            summary_rows[-1]["n_families_tree"] = len(tr)
            summary_rows[-1]["n_monophyletic_unrooted"] = sum(
                r["monophyletic_unrooted"] for r in tr)

    pd.DataFrame(summary_rows).to_csv(os.path.join(args.out, "metric_summary.tsv"), sep="\t", index=False)
    pd.DataFrame(fam_rows).to_csv(os.path.join(args.out, "family_separation.tsv"), sep="\t", index=False)
    pd.DataFrame(tree_rows).to_csv(os.path.join(args.out, "tree_monophyly.tsv"), sep="\t", index=False)
    with open(os.path.join(args.out, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary_rows, fh, ensure_ascii=False, indent=2)

    # AUC heatmap
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import seaborn as sns
        metrics = [m for m in METRICS if any(k[1] == m for k in all_auc)]
        mat = pd.DataFrame(index=PANELS, columns=metrics, dtype=float)
        for p in PANELS:
            for m in metrics:
                mat.loc[p, m] = all_auc.get((p, m), np.nan)
        plt.figure(figsize=(1.6 * len(metrics) + 2, 0.7 * len(PANELS) + 2))
        sns.heatmap(mat.astype(float), annot=True, fmt=".2f", cmap="viridis",
                    vmin=0.5, vmax=1.0, cbar_kws={"label": "same-family ROC-AUC"})
        plt.title("MPACT same-family separation (one representative per genus)")
        plt.tight_layout()
        plt.savefig(os.path.join(args.out, "auc_heatmap.png"), dpi=200)
        plt.close()
    except Exception as exc:  # pragma: no cover
        print("plot skipped:", exc)

    print(f"metrics: {len(summary_rows)}  family rows: {len(fam_rows)}  tree rows: {len(tree_rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
