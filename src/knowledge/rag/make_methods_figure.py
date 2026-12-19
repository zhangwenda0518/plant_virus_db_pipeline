# -*- coding: utf-8 -*-
"""Generate Figure 1 for the Plant Virus Knowledge Base methods section.

Panels
  A  document composition by source (log scale)
  B  production retrieval + evaluation protocol
  C  R@10 on the 596-question benchmark (overall + per source)

Inputs: eval/kb_eval_20261129.json (numbers copied from the 2026-11-29 run
and /knowledge/stats). Outputs: src/web/site/lib/kb_methods_figure.svg + .png (300 dpi).

    python src/knowledge/rag/make_methods_figure.py
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.gridspec import GridSpec
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

ROOT = Path(__file__).resolve().parent.parent.parent.parent
DATA = Path(__file__).resolve().parent / "eval" / "kb_eval_20261129.json"
OUT_SVG = ROOT / "src/web/site" / "lib" / "kb_methods_figure.svg"
OUT_PNG = ROOT / "src/web/site" / "lib" / "kb_methods_figure.png"

BLUE = "#1f6fa9"
TEAL = "#0f766e"
GREEN = "#2f8f6b"
AMBER = "#b45309"
PURPLE = "#6a4c93"
SLATE = "#64748b"
INK = "#1a2e3b"
LIGHT = "#f7f9fb"

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 8.8,
    "axes.titlesize": 10.0,
    "axes.labelsize": 8.4,
    "axes.edgecolor": "#cfd8e3",
    "axes.linewidth": 0.8,
    "xtick.labelsize": 8.0,
    "ytick.labelsize": 8.2,
    "svg.fonttype": "none",
    "figure.facecolor": "white",
    "axes.facecolor": "white",
})


def panel_a(ax, corpus):
    sources = corpus["sources"]
    rows = sorted(sources.items(), key=lambda kv: kv[1], reverse=True)
    colors = {"Papers": BLUE, "ViroidDB": GREEN, "Antivirals": AMBER,
              "CountryRegs": TEAL, "DPV": PURPLE, "ICTV": SLATE}
    ys = list(range(len(rows)))[::-1]
    vals = [v for _, v in rows]
    labels = []
    for name, _ in rows:
        if name == "CountryRegs":
            labels.append("CountryRegs\n(149 countries)")
        else:
            labels.append(name)
    ax.barh(ys, vals, color=[colors.get(n, SLATE) for n, _ in rows],
            height=0.62, edgecolor="white", linewidth=0.6, zorder=3)
    ax.set_yticks(ys)
    ax.set_yticklabels(labels, linespacing=1.15)
    ax.set_xscale("log")
    ax.set_xlim(120, 90000)
    ax.set_xticks([100, 1000, 10000])
    ax.set_xticklabels(["100", "1k", "10k"])
    ax.set_xlabel("Documents (log scale)", color=SLATE)
    ax.grid(axis="x", color="#dfe6ee", linewidth=0.6, linestyle=":", zorder=0)
    ax.set_axisbelow(True)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    for y, v in zip(ys, vals):
        ax.text(v * 1.14, y, format(v, ","), va="center", ha="left",
                fontsize=8.6, color=INK, fontweight="bold")
    ax.set_title("A · Document composition", loc="left", fontweight="bold",
                 color=INK, pad=26)
    ax.text(0.0, 1.035, "49,713 documents · 137,227 passages",
            transform=ax.transAxes, fontsize=7.9, color=SLATE)


def box(ax, x, y, w, h, text, fill, edge, fs=7.9, bold=False):
    p = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.010,rounding_size=0.018",
                       linewidth=0.8, edgecolor=edge, facecolor=fill, zorder=2)
    ax.add_patch(p)
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center",
            fontsize=fs, color=INK, linespacing=1.3,
            fontweight="bold" if bold else "normal", zorder=3)


def panel_b(ax, prod):
    ax.set_xlim(0, 1)
    ax.set_ylim(-0.02, 1.06)
    ax.axis("off")
    ax.text(0.0, 1.015, "B · Retrieval and evaluation protocol",
            transform=ax.transAxes, fontsize=10.0, fontweight="bold", color=INK)
    steps = [
        ("Query", "#eef5fb", BLUE, "user question"),
        ("Hybrid retrieval\nBM25 top-50  ∥  bge-m3 dense top-25", "#eaf5f1", TEAL,
         "two independent legs"),
        ("RRF fusion (k = 60)\nper-document cap 2", "#f4f0fa", PURPLE,
         "rank fusion, ≤2 passages/doc"),
        ("Structural lookup / expansion\nevidence coverage check", "#fff7e8", AMBER,
         "DPV / ICTV section stitching"),
        ("Grounded answer\ninline citations + source cards", "#eef5fb", BLUE,
         "citation validity check"),
    ]
    x, w, h = 0.02, 0.56, 0.102
    ys = [0.88, 0.70, 0.52, 0.34, 0.16]
    for (text, fill, edge, note), y in zip(steps, ys):
        box(ax, x, y, w, h, text, fill, edge, fs=8.0,
            bold=text in ("Query",))
        ax.text(0.615, y + h / 2, note, va="center", ha="left",
                fontsize=7.2, color=SLATE, style="italic")
    for y in ys[:-1]:
        ax.add_patch(FancyArrowPatch((x + w / 2, y - 0.006),
                                     (x + w / 2, y - 0.075),
                                     arrowstyle="-|>", mutation_scale=8,
                                     color=SLATE, linewidth=0.9, zorder=1))
    ps = prod["per_source"]
    eval_text = ("Evaluation · 596 questions "
                 f"(CountryRegs {ps['CountryRegs']['n']} · DPV {ps['DPV']['n']} · "
                 f"ICTV {ps['ICTV']['n']} · Papers {ps['Papers']['n']})\n"
                 "Hit = any gold (source, title, section) in top-10 · "
                 f"R@10 / MRR · {prod['hardware']} · {prod['seconds_per_query']:.2f} s/query")
    ax.text(0.02, 0.015, eval_text, fontsize=7.0, color="#3d566b",
            va="bottom", ha="left", linespacing=1.5,
            bbox=dict(boxstyle="round,pad=0.35", facecolor=LIGHT,
                      edgecolor="#dbe4ee", linewidth=0.6))


def panel_c(ax, prod):
    ps = prod["per_source"]
    labels = ["Overall", "CountryRegs", "DPV", "ICTV", "Papers"]
    subs = ["", f"n={ps['CountryRegs']['n']}", f"n={ps['DPV']['n']}",
            f"n={ps['ICTV']['n']}", f"n={ps['Papers']['n']}"]
    vals = [prod["overall"]["r10"], ps["CountryRegs"]["r10"],
            ps["DPV"]["r10"], ps["ICTV"]["r10"], ps["Papers"]["r10"]]
    cis = [prod["overall"]["ci95"], ps["CountryRegs"]["ci95"],
           ps["DPV"]["ci95"], ps["ICTV"]["ci95"], ps["Papers"]["ci95"]]
    colors = [BLUE, GREEN, GREEN, GREEN, GREEN]
    ys = list(range(len(labels)))[::-1]
    bars = ax.barh(ys, vals, color=colors, height=0.58,
                   edgecolor="white", linewidth=0.6, zorder=3)
    bars[0].set_edgecolor(BLUE)
    bars[0].set_linewidth(1.3)
    ax.errorbar(vals, ys,
                xerr=[[v - c[0] for v, c in zip(vals, cis)],
                      [c[1] - v for v, c in zip(vals, cis)]],
                fmt="none", ecolor=INK, elinewidth=1.0, capsize=2.4,
                capthick=1.0, zorder=4)
    ax.set_yticks(ys)
    ax.set_yticklabels([f"{l}\n{s}" if s else l for l, s in zip(labels, subs)],
                       linespacing=1.1)
    ax.set_xlim(0.80, 1.02)
    ax.set_xlabel("Recall@10", color=SLATE)
    ax.grid(axis="x", color="#dfe6ee", linewidth=0.6, linestyle=":", zorder=0)
    ax.set_axisbelow(True)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    for y, v, c in zip(ys, vals, cis):
        ax.text(c[1] + 0.005, y, f"{v:.3f}", va="center", ha="left",
                fontsize=8.5, color=INK, fontweight="bold")
    ax.set_title("C · Retrieval quality", loc="left", fontweight="bold",
                 color=INK, pad=26)
    ax.text(0.0, 1.035, "R@10 · 596 questions · top-10 · 95% Wilson CI",
            transform=ax.transAxes, fontsize=8.0, color=SLATE)
    ax.text(0.0, -0.235,
            "Reference (pre-expansion corpus): BM25 0.847 · ONNX rerank 0.906",
            transform=ax.transAxes, fontsize=7.0, color=SLATE, style="italic")


def main() -> int:
    data = json.loads(DATA.read_text(encoding="utf-8"))
    fig = plt.figure(figsize=(15.0, 5.8))
    gs = GridSpec(1, 3, width_ratios=[1.02, 1.46, 1.02], wspace=0.34,
                  left=0.045, right=0.99, top=0.86, bottom=0.16)
    panel_a(fig.add_subplot(gs[0, 0]), data["corpus"])
    panel_b(fig.add_subplot(gs[0, 1]), data["production"])
    panel_c(fig.add_subplot(gs[0, 2]), data["production"])
    OUT_SVG.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT_SVG, bbox_inches="tight", facecolor="white")
    fig.savefig(OUT_PNG, dpi=300, bbox_inches="tight", facecolor="white")
    print("wrote", OUT_SVG, OUT_SVG.stat().st_size, "bytes")
    print("wrote", OUT_PNG, OUT_PNG.stat().st_size, "bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
