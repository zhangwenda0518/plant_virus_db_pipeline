# -*- coding: utf-8 -*-
"""Build submission-grade comparison assets: Table 1 (CSV/MD/TeX) + Fig. 6.

Run: python -I publication/nar-compare/build_comparison_assets.py

Outputs (publication/nar-compare/comparison/):
  table1_capability_comparison.csv
  table1_capability_comparison.md
  table1_capability_comparison.tex
  fig6_comparison.pdf / .png   (A: breadth of this resource; B: capability matrix)

Number provenance: data/site/DATA_VERSION (VERSION=2026-11-29), src/web/site/numbers.html,
data/site/coverage_matrix.json, PVDIVE_PVDCDB_COMPARE_20261122.md,
PVDCDB_ABSORPTION_20261103.md, ICTV MSL41.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "comparison"
OUT.mkdir(parents=True, exist_ok=True)
ROOT = HERE.parent.parent
MATRIX = ROOT / "data" / "site" / "coverage_matrix.json"

DBS = [
    "PVDP",
    "PVDive",
    "PVDCDB",
    "DPV",
    "PLVdb",
    "ViralZone",
    "ICTV VMR",
]

# Each cell: (level, text). level: 2 = full, 1 = partial, 0 = absent.
ROWS = [
    (
        "Primary record unit",
        [
            (2, "GenBank accession -> sequence / species"),
            (2, "Isolate / sample (DSMZ collection)"),
            (2, "Curated virus record (AVD-V)"),
            (2, "Virus description (datasheet)"),
            (2, "Species / sequence record"),
            (2, "Family / genus entry"),
            (2, "Species taxon"),
        ],
    ),
    (
        "Taxonomic baseline",
        [
            (2, "ICTV MSL41 (2026-03-20) + NCBI taxid; 5,189 labels (NR)"),
            (2, "DSMZ names; WFO / ChecklistBank host backbone"),
            (2, "Internal AVD-V identifiers"),
            (2, "Names as used per datasheet"),
            (2, "Own species labels"),
            (1, "ICTV-aligned, family / genus level"),
            (2, "Authoritative"),
        ],
    ),
    (
        "Plant-virus species coverage",
        [
            (2, "2,607 official MSL41 species; 2,603 / 2,782 (93.6%) of strict plant universe"),
            (2, "2,832 virus names"),
            (2, "~5,000 virus / subviral records"),
            (1, "Datasheets only (count not asserted)"),
            (1, "Per-site count (not measured here)"),
            (1, "Family / genus level"),
            (2, "17,554 species; 2,782 with plant hosts"),
        ],
    ),
    (
        "Sequence records",
        [
            (2, "8,575 NR refs (8,787 clustered); 213,112 full records"),
            (1, "1,141 accessions"),
            (1, "38,272 accessions"),
            (0, "-"),
            (1, "Sequences per record"),
            (0, "-"),
            (0, "-"),
        ],
    ),
    (
        "Genome annotation",
        [
            (1, "CDS tables (QC-flagged) + maps; below DPV curation for some taxa"),
            (1, "Sequence viewer; no CDS tables"),
            (1, "Sequence retrieval; no CDS tables"),
            (2, "Curated descriptive text + figures"),
            (0, "-"),
            (1, "Schematic genomes"),
            (0, "-"),
        ],
    ),
    (
        "Detection primers",
        [
            (2, "83,830 PCR / qPCR pairs (4,789 species) + 21,740 LAMP sets (7,235 rank-1)"),
            (0, "-"),
            (0, "-"),
            (1, "Some assays in text"),
            (0, "-"),
            (0, "-"),
            (0, "-"),
        ],
    ),
    (
        "3D structures",
        [
            (2, "48,795 RVPSD models (4,224 species); 14,508 best (4,067); 13,519 Atlas (4,448)"),
            (0, "-"),
            (1, "4,962 (AFDB 4,668 + PDB 294)"),
            (0, "-"),
            (0, "-"),
            (1, "Some PDB links"),
            (0, "-"),
        ],
    ),
    (
        "Host / vector / transmission",
        [
            (2, "15,657 host links (3,260 hosts); 1,910 viruses with vector associations (2,092 triplets; 1,768 unique); evidence tiers"),
            (2, "267 standardized hosts"),
            (2, "~1,900 hosts; virus-host links"),
            (1, "Narrative"),
            (1, "Host fields"),
            (1, "Narrative"),
            (1, "Host source only"),
        ],
    ),
    (
        "Disease / symptom",
        [
            (1, "379 disease entities (88.9% supported); 7,122 photos (10.9% of species have ≥1)"),
            (1, "Weak (host / isolate-centric)"),
            (2, "4,831 diseases; 4,870 disease-symptom relations"),
            (1, "Plate figures"),
            (0, "-"),
            (0, "-"),
            (0, "-"),
        ],
    ),
    (
        "Control / quarantine",
        [
            (2, "7,649 records; 3,048 strategy relations; 1,954 quarantine entries / 33 jurisdictions"),
            (0, "-"),
            (2, "2,156 records + EPPO 455"),
            (1, "Narrative"),
            (0, "-"),
            (0, "-"),
            (0, "-"),
        ],
    ),
    (
        "Literature linkage",
        [
            (2, "33,325 tracked records; 6,525 AI-assisted readings"),
            (0, "-"),
            (0, "-"),
            (1, "References per datasheet"),
            (0, "-"),
            (1, "Selected references"),
            (0, "-"),
        ],
    ),
    (
        "Bulk download",
        [
            (2, "FASTA / TSV / JSON / SQLite"),
            (1, "API only (no bulk page observed)"),
            (1, "Entity CSV links broken (measured)"),
            (0, "-"),
            (0, "-"),
            (0, "-"),
            (1, "MSL download"),
        ],
    ),
    (
        "Programmatic API",
        [
            (2, "REST, OpenAPI 3, 72 datasets + 57 custom routes, MCP server (13 tools, 6 resources, 3 prompts) + 3 agent skills"),
            (2, "REST v1.1.0, field-level provenance"),
            (1, "JSON, undocumented"),
            (0, "-"),
            (0, "-"),
            (0, "-"),
            (0, "-"),
        ],
    ),
    (
        "Update model",
        [
            (2, "Monthly incremental + versioned snapshots (DATA_VERSION)"),
            (2, "Collection-driven"),
            (1, "Snapshot (2026-07)"),
            (1, "Periodic editions"),
            (1, "Not stated"),
            (1, "Periodic"),
            (2, "Annual MSL release"),
        ],
    ),
    (
        "Reuse licence",
        [
            (2, "Code MIT; curated layers CC BY 4.0"),
            (2, "CC BY 4.0"),
            (1, "Free, no login (terms not stated)"),
            (1, "Per-site terms"),
            (1, "Per-site terms"),
            (1, "Per-site terms"),
            (1, "Free download (MSL)"),
        ],
    ),
]

SYM = {2: "\u25cf", 1: "\u25d0", 0: "\u2014"}

CAPTION = (
    "Comparison of PVDP with representative plant-virus resources. "
    "Filled circle, first-class curated feature; half circle, partial or derived; "
    "em dash, not available. Units differ by column (accession, species, isolate, "
    "datasheet) and totals are therefore not comparable across columns. Counts for "
    "PVDP are from the frozen snapshot VERSION=2026-12-07; counts for "
    "PVDive and PVDCDB are from their published papers/APIs; capability cells for "
    "DPV, PLVdb and ViralZone are qualitative and taken from their official sites "
    "(accessed 2026-12-07)."
)

FOOTNOTES = [
    "PVDP: 8,575 non-redundant reference sequences (8,787 clustered records) and 213,112 full sequence records; 2,607 official MSL41 species, 2,603 of which have plant hosts (93.6% of the strict plant universe of 2,782). Counting rules: data/site/NUMBERS.md.",
    "PVDive (DSMZ; NAR 2026; doi:10.1093/nar/gkag1085): 832 isolates, 2,832 virus names, 267 host plants and 1,141 accessions in REST API v1.1.0 (dataset 2026-09-30).",
    "PVDCDB (CCNU; NAR 2026; doi:10.1093/nar/gkag1094): data as of 2026-07; ~5,000 virus/subviral records, 38,272 accessions, 4,831 disease names, 4,962 structures, 25,380 molecules.",
    "ICTV VMR MSL41 (2026-03-20): 17,554 species; 2,782 species with plants in their host source (strict plant-virus universe).",
    "DPV, PLVdb and ViralZone are included as complementary reference resources; no counts are asserted for them here because they do not publish machine-readable totals in a comparable unit.",
    "PVDive and PVDCDB cover isolates/diseases, respectively; PVDP covers sequences, structures and tools. The three are complementary rather than substitutable.",
]


def write_csv() -> Path:
    p = OUT / "table1_capability_comparison.csv"
    with p.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["Dimension"] + DBS)
        for name, cells in ROWS:
            w.writerow([name] + [f"{SYM[lvl]} {txt.replace('->', '\u2192')}" if txt != "-" else SYM[0] for lvl, txt in cells])
    return p


def write_md() -> Path:
    p = OUT / "table1_capability_comparison.md"
    lines = ["# Table 1. Comparison with representative plant-virus resources", ""]
    lines.append(CAPTION)
    lines.append("")
    lines.append("| Dimension | " + " | ".join(DBS) + " |")
    lines.append("|---|" + "---|" * len(DBS))
    for name, cells in ROWS:
        vals = []
        for lvl, txt in cells:
            vals.append(SYM[lvl] if txt == "-" else f"{SYM[lvl]} {txt.replace('->', '\u2192')}")
        lines.append(f"| **{name}** | " + " | ".join(vals) + " |")
    lines.append("")
    lines.append("**Footnotes**")
    for i, fn in enumerate(FOOTNOTES, 1):
        lines.append(f"{i}. {fn}")
    lines.append("")
    lines.append("Symbols: \u25cf first-class curated feature; \u25d0 partial or derived; \u2014 not available.")
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def tex_escape(s: str) -> str:
    rep = {
        "\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$",
        "#": r"\#", "_": r"\_", "{": r"\{", "}": r"\}",
        "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
        "->": r"$\rightarrow$", "/": r"/",
    }
    for a, b in rep.items():
        s = s.replace(a, b)
    return s


def write_tex() -> Path:
    p = OUT / "table1_capability_comparison.tex"
    L = [
        r"% Requires: \usepackage{booktabs,tabularx,amssymb,textcomp}",
        r"% Define once in the preamble:",
        r"\providecommand{\C}{\textbullet}\providecommand{\P}{$\circ$}\providecommand{\N}{---}",
        r"\begin{table*}[t]",
        r"\centering",
        r"\footnotesize",
        r"\caption{" + tex_escape(CAPTION) + r"}",
        r"\label{tab:comparison}",
        r"\begin{tabularx}{\textwidth}{@{}>{\raggedright\arraybackslash}p{2.55cm}*{7}{>{\raggedright\arraybackslash}X}@{}}",
        r"\toprule",
        r"\textbf{Dimension} & " + " & ".join(r"\textbf{" + tex_escape(d) + "}" for d in DBS) + r" \\",
        r"\midrule",
    ]
    for name, cells in ROWS:
        vals = []
        for lvl, txt in cells:
            mark = {2: r"\C", 1: r"\P", 0: r"\N"}[lvl]
            vals.append(mark if txt == "-" else mark + " " + tex_escape(txt))
        L.append(r"\textbf{" + tex_escape(name) + "} & " + " & ".join(vals) + r" \\")
    L += [
        r"\bottomrule",
        r"\end{tabularx}",
        r"\vspace{2pt}",
        r"{\scriptsize",
    ]
    for i, fn in enumerate(FOOTNOTES, 1):
        L.append(rf"\textsuperscript{{{i}}} {tex_escape(fn)}\\")
    L += [
        r"Symbols: \C{} first-class curated feature; \P{} partial or derived; \N{} not available.}",
        r"\end{table*}",
    ]
    p.write_text("\n".join(L) + "\n", encoding="utf-8")
    return p


def compute_breadth() -> tuple[list[str], list[float], int]:
    data = json.loads(MATRIX.read_text(encoding="utf-8"))
    n = len(data)

    def rate(fn) -> float:
        return round(100.0 * sum(1 for r in data if fn(r)) / n, 1)

    dims = {
        "Sequence": lambda r: (r.get("ref_records") or 0) > 0 or (r.get("n_full") or 0) > 0,
        "Host": lambda r: (r.get("n_hosts_metadata") or 0) > 0 or (r.get("n_hosts_curated") or 0) > 0,
        "Geography": lambda r: (r.get("n_countries") or 0) > 0,
        "Primer": lambda r: (r.get("primers_count") or 0) > 0,
        "Structure": lambda r: (r.get("structure_proteins") or 0) > 0,
        "Literature": lambda r: (r.get("n_papers") or 0) > 0 or (r.get("n_epmc") or 0) > 0,
        "Symptom": lambda r: (r.get("has_symptom") or 0) > 0,
        "Vector": lambda r: (r.get("has_vector") or 0) > 0 or (r.get("n_vector_rel") or 0) > 0,
        "Photo": lambda r: (r.get("photos_count") or 0) > 0 or (r.get("has_photo") or 0) > 0,
        "DPV link": lambda r: (r.get("has_dpv") or 0) > 0,
    }
    pairs = sorted(((k, rate(fn)) for k, fn in dims.items()), key=lambda kv: -kv[1])
    labels = [k for k, _ in pairs]
    values = [v for _, v in pairs]
    return labels, values, n


# Capability matrix for Fig. 6B: 7 resources x 9 capabilities, same 3-level coding.
MATRIX_ROWS = [
    "Sequences", "Genome annotation", "Primers", "3D structures", "Host",
    "Vector", "Disease / symptom", "Control", "Literature", "API / bulk",
]
MATRIX_VALS = {
    "PVDP": [2, 2, 2, 2, 2, 2, 1, 2, 2, 2],
    "PVDive": [1, 1, 0, 0, 2, 0, 0, 0, 0, 2],
    "PVDCDB": [2, 1, 0, 2, 2, 0, 2, 2, 0, 1],
    "DPV": [0, 2, 0, 0, 1, 1, 2, 1, 1, 0],
    "PLVdb": [1, 0, 0, 0, 1, 0, 0, 0, 0, 0],
    "ViralZone": [0, 1, 0, 1, 1, 1, 0, 0, 1, 0],
    "ICTV VMR": [0, 0, 0, 0, 1, 0, 0, 0, 0, 1],
}


def draw_figure(pdf: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import ListedColormap
    from matplotlib.patches import Patch

    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"],
        "font.size": 7,
        "axes.linewidth": 0.6,
        "axes.edgecolor": "#333333",
    })

    labels, values, n = compute_breadth()
    fig = plt.figure(figsize=(7.09, 3.35))
    gs = fig.add_gridspec(1, 2, width_ratios=[1.0, 1.32], wspace=0.55)

    # Panel A: breadth bars
    ax = fig.add_subplot(gs[0, 0])
    y = list(range(len(labels)))[::-1]
    bars = ax.barh(y, values, color="#2c6e49", height=0.62, edgecolor="none")
    for b, v in zip(bars, values):
        ax.text(v + 1.2, b.get_y() + b.get_height() / 2, f"{v:.1f}",
                va="center", fontsize=6.2, color="#333333")
    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=6.6)
    ax.set_xlim(0, 112)
    ax.set_xlabel(f"Species with $\\geq$1 record (%)", fontsize=6.8)
    ax.set_title("A  Breadth of this resource", loc="left", fontsize=7.6, fontweight="bold")
    ax.text(0, -0.22, f"n = {n:,} searchable species (coverage matrix, 2026-12)",
            transform=ax.transAxes, fontsize=5.8, color="#666666")
    ax.tick_params(axis="x", labelsize=6, length=2)
    ax.tick_params(axis="y", length=0)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.grid(axis="x", color="#e6e6e6", linewidth=0.5)
    ax.set_axisbelow(True)

    # Panel B: capability matrix
    ax2 = fig.add_subplot(gs[0, 1])
    cols = list(MATRIX_VALS)
    grid = [[MATRIX_VALS[c][i] for c in cols] for i in range(len(MATRIX_ROWS))]
    cmap = ListedColormap(["#f2f4f6", "#9fc5d8", "#1a5276"])
    ax2.imshow(grid, cmap=cmap, vmin=0, vmax=2, aspect="auto")
    ax2.set_xticks(range(len(cols)))
    ax2.set_xticklabels(["PVDP", "PVDive", "PVDCDB", "DPV", "PLVdb", "ViralZone", "ICTV"],
                        fontsize=5.8)
    ax2.set_yticks(range(len(MATRIX_ROWS)))
    ax2.set_yticklabels(MATRIX_ROWS, fontsize=6.2)
    ax2.set_title("B  Capability coverage across resources", loc="left", fontsize=7.6, fontweight="bold")
    ax2.tick_params(length=0)
    # grid lines
    for i in range(len(MATRIX_ROWS) + 1):
        ax2.axhline(i - 0.5, color="white", linewidth=1.2)
    for j in range(len(cols) + 1):
        ax2.axvline(j - 0.5, color="white", linewidth=1.2)
    for s in ax2.spines.values():
        s.set_visible(False)
    handles = [Patch(facecolor="#1a5276", label="full"),
               Patch(facecolor="#9fc5d8", label="partial"),
               Patch(facecolor="#f2f4f6", edgecolor="#cccccc", label="absent")]
    ax2.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, -0.16),
               ncol=3, frameon=False, fontsize=5.8, handlelength=1.0, columnspacing=1.2)
    ax2.text(0, -0.30, "Qualitative codes from documented features (2026-12-07); not measured completeness.",
             transform=ax2.transAxes, fontsize=5.6, color="#666666")

    fig.savefig(pdf, bbox_inches="tight", pad_inches=0.04)
    fig.savefig(pdf.with_suffix(".png"), dpi=300, bbox_inches="tight", pad_inches=0.04)
    plt.close(fig)


def main() -> int:
    for fn in (write_csv, write_md, write_tex):
        p = fn()
        print(p.relative_to(ROOT), p.stat().st_size)
    pdf = OUT / "fig6_comparison.pdf"
    draw_figure(pdf)
    for p in (pdf, pdf.with_suffix(".png")):
        print(p.relative_to(ROOT), p.stat().st_size)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
