#!/usr/bin/env python3
"""Plots for the MPACT 42-family analysis: family-level median matrices,
AUC/top-1 bars and per-family separation heatmaps."""
from __future__ import annotations

import csv
import os
from itertools import combinations

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import seaborn as sns

PANELS = ["cp", "rdrp", "replicase", "rep"]
METRICS = {
    "identity": ("{p}_seq/out/needle_dir", "out_ident_matrix.csv", True, "identity %"),
    "similarity": ("{p}_seq/out/needle_dir", "out_simil_matrix.csv", True, "similarity %"),
    "ml_distance": ("{p}_seq/out/iqtree_dir", "out_mldist_matrix.csv", False, "ML distance"),
    "tm_score": ("{p}_struct/out/TMalign_dir", "out_tmscores_matrix.csv", True, "TM-score"),
    "3di": ("{p}_3di/out/needle3Di_dir", "out_3Di_simil_matrix.csv", True, "3Di similarity %"),
}


def load_meta(panels_dir: str, panel: str) -> dict[str, str]:
    path = os.path.join(panels_dir, panel, "selection.tsv")
    with open(path, encoding="utf-8") as fh:
        return {r["label"].strip(): r["family"].strip()
                for r in csv.DictReader(fh, delimiter="\t")}


def family_matrix(df: pd.DataFrame, meta: dict[str, str], higher: bool,
                  metric: str) -> pd.DataFrame:
    labels = [x for x in df.index if x in meta]
    fams = sorted({meta[x] for x in labels})
    out = pd.DataFrame(np.nan, index=fams, columns=fams)
    vals: dict[tuple[str, str], list[float]] = {}
    for a, b in combinations(labels, 2):
        fa, fb = meta[a], meta[b]
        vals.setdefault((fa, fb), []).append(float(df.loc[a, b]))
    for (fa, fb), v in vals.items():
        med = float(np.median(v))
        out.loc[fa, fb] = med
        out.loc[fb, fa] = med
    diag = 1.0 if metric == "tm_score" else (100.0 if higher else 0.0)
    arr = out.to_numpy(copy=True)
    np.fill_diagonal(arr, diag)
    return pd.DataFrame(arr, index=fams, columns=fams)


def main() -> int:
    runs, panels_dir, out = "results/raw", "panels", "results/figures"
    os.makedirs(out, exist_ok=True)
    summary = pd.read_csv("results/metric_summary.tsv", sep="\t")
    famsep = pd.read_csv("results/family_separation.tsv", sep="\t")

    for panel in PANELS:
        meta = load_meta(panels_dir, panel)
        metrics = [m for m in METRICS if os.path.isfile(
            os.path.join(runs, METRICS[m][0].format(p=panel), METRICS[m][1]))]
        if not metrics:
            continue
        n = len(metrics)
        cols = min(3, n)
        rows = (n + cols - 1) // cols
        fig, axes = plt.subplots(rows, cols, figsize=(7 * cols, 6.6 * rows),
                                 squeeze=False)
        for ax, m in zip(axes.ravel(), metrics):
            sub, fname, higher, label = METRICS[m]
            df = pd.read_csv(os.path.join(runs, sub.format(p=panel), fname), index_col=0)
            df.index = [str(x).strip() for x in df.index]
            df.columns = [str(x).strip() for x in df.columns]
            fm = family_matrix(df, meta, higher, m)
            vmin, vmax = (0, 100) if higher and m != "tm_score" else ((0, 1) if m == "tm_score" else (None, None))
            sns.heatmap(fm.astype(float), ax=ax, cmap="RdBu_r" if higher else "RdBu",
                        vmin=vmin, vmax=vmax, square=True, cbar_kws={"shrink": .7})
            ax.set_title(f"{m} (family medians)")
            ax.tick_params(labelsize=5)
        for ax in axes.ravel()[n:]:
            ax.axis("off")
        fig.suptitle(f"{panel}: family-level median MPACT values ({len(meta)} genera)", y=1.01)
        fig.tight_layout()
        fig.savefig(os.path.join(out, f"family_matrix_{panel}.png"), dpi=180,
                    bbox_inches="tight")
        plt.close(fig)

    # AUC / top-1 bars
    for metric in ["auc", "top1_family_accuracy"]:
        piv = summary.pivot(index="panel", columns="metric", values=metric).reindex(PANELS)
        ax = piv.plot(kind="bar", figsize=(11, 4.5), rot=0)
        ax.set_ylim(0.4 if metric == "auc" else 0, 1.0)
        ax.set_ylabel(metric)
        ax.set_title("MPACT same-family separation (one representative per genus)")
        ax.legend(title="metric", bbox_to_anchor=(1.02, 1), loc="upper left")
        ax.grid(axis="y", alpha=.3)
        plt.tight_layout()
        plt.savefig(os.path.join(out, f"bar_{metric}.png"), dpi=200)
        plt.close()

    # per-family AUC heatmap (best panel per family)
    if not famsep.empty:
        piv = famsep.pivot_table(index="family", columns="metric", values="auc_family")
        piv = piv.reindex(columns=[m for m in METRICS if m in piv.columns])
        plt.figure(figsize=(8, max(6, .28 * len(piv))))
        sns.heatmap(piv.astype(float), cmap="viridis", vmin=0.3, vmax=1.0,
                    annot=True, fmt=".2f", annot_kws={"fontsize": 6},
                    cbar_kws={"label": "family-vs-neighbours AUC"})
        plt.title("Per-family separability (family vs nearest other families)")
        plt.tight_layout()
        plt.savefig(os.path.join(out, "family_auc_heatmap.png"), dpi=180)
        plt.close()

    print("figures written to", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
