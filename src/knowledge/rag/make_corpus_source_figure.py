# -*- coding: utf-8 -*-
"""make_corpus_source_figure.py

Every source behind the plant-virus RAG assistant, on one canvas.

The assistant draws on two layers that behave differently and are therefore drawn
as two rows rather than one mixed axis:

  indexed corpora    sliced into passages at build time, so a share is meaningful
  on-demand tools    hit at query time (profile / primers / structures / literature),
                     nothing pre-indexed, so no share exists

Numbers are one consistent snapshot: kb_sag2.sqlite rebuilt 2026-12-12 from the
same loader set the server uses (VirusHostDB and CNKI now included).

    python src/knowledge/rag/make_corpus_source_figure.py

Outputs figs/rag_corpus_sources.{png,pdf,svg} + .json
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

HERE = Path(__file__).resolve().parent
OUT = HERE / "figs"
OUT.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------- data
# name, passages, colour, documents, description   (snapshot 2026-12-12)
CORPORA = [
    ("Papers", 63869, "#0072B2", 32861,
     "PubMed / bioRxiv / Crossref / OpenAlex abstracts"),
    ("ViroidDB", 36003, "#009E73", 161,
     "viroids, 161 species-level records"),
    ("ICTV", 13376, "#56B4E9", 192,
     "family-level taxonomy reports"),
    ("DPV", 12291, "#E69F00", 365,
     "Descriptions of Plant Viruses"),
    ("CountryRegs", 6807, "#CC79A7", 926,
     "quarantine regulations, 149 countries"),
    ("CNKI", 4820, "#7F7F7F", 3068,
     "Chinese records mapped to plant viruses"),
    ("Antivirals", 1674, "#D55E00", 1670,
     "compound-virus documents"),
    ("VirusHostDB", 1307, "#000000", 1184,
     "plant hosts with their known viruses"),
]

TOOLS = [
    ("Virus Profile", "5,512 curated virus dossiers"),
    ("Primers", "83,830 PCR/qPCR pairs"),
    ("Structure", "RVPSD models + UniProt"),
    ("Literature", "paper cards with DOI"),
]

PASS_TOTAL = sum(p for _, p, _, _, _ in CORPORA)          # 140,147
DOC_TOTAL = sum(d for _, _, _, d, _ in CORPORA)          # 40,427
CARD_DOCS, CARD_PASSAGES = 49771, 137328

INK = "#22282C"
MUTED = "#6C767C"
RULE = "#D6DEE3"

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "svg.fonttype": "none",
    "pdf.fonttype": 42,
})


def main() -> int:
    fig = plt.figure(figsize=(7.6, 4.4))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    L, R = 0.045, 0.955
    W = R - L

    # ---------------------------------------------------------- title
    ax.text(L, 0.978, "Every source behind the RAG assistant",
            fontsize=13.2, fontweight="bold", color=INK, va="top")
    ax.text(L, 0.934,
            f"{PASS_TOTAL:,} indexed passages from {len(CORPORA)} corpora  ·  "
            f"plus {len(TOOLS)} on-demand tool sources  ·  "
            f"{DOC_TOTAL:,} documents ingested",
            fontsize=8.2, color=MUTED, va="top")

    # ---------------------------------------------------------- indexed bar
    bar_y, bar_h = 0.700, 0.120
    ax.text(L, 0.878, "Indexed corpora",
            fontsize=9.8, fontweight="bold", color=INK, va="center")
    ax.text(L, 0.842,
            "share of the passage index, the budget retrieval actually spends",
            fontsize=7.4, color=MUTED, va="center")

    x = L
    for name, p, col, _d, _s in CORPORA:
        w = p / PASS_TOTAL * W
        ax.add_patch(Rectangle((x, bar_y), w, bar_h, facecolor=col,
                               edgecolor="white", linewidth=1.2, zorder=3))
        frac = p / PASS_TOTAL
        if frac >= 0.075:
            lines = [name, f"{p:,}", f"{frac * 100:.1f}%"]
        elif frac >= 0.05:
            lines = [name, f"{frac * 100:.1f}%"]
        else:
            lines = []
        if lines:
            ax.text(x + w / 2, bar_y + bar_h / 2, "\n".join(lines), ha="center",
                    va="center", color="white", fontsize=7.4 if len(lines) > 1 else 6.8,
                    fontweight="bold", linespacing=1.35, zorder=4)
        x += w

    # ---------------------------------------------------------- legend table
    top = 0.658
    row_gap = 0.062
    col_x = [L, L + W / 2]
    rows_per_col = 4
    for i, (name, p, col, docs, sub) in enumerate(CORPORA):
        cx = col_x[i // rows_per_col]
        cy = top - (i % rows_per_col) * row_gap
        ax.add_patch(Rectangle((cx, cy - 0.014), 0.017, 0.028, facecolor=col,
                               linewidth=0, zorder=3))
        ax.text(cx + 0.028, cy + 0.008, name, fontsize=8.0, fontweight="bold",
                color=INK, va="center")
        ax.text(cx + 0.028 + 0.142, cy + 0.008,
                f"{p:,} passages · {p / PASS_TOTAL * 100:.1f}%",
                fontsize=7.4, color=INK, va="center")
        ax.text(cx + 0.028, cy - 0.0145, f"{sub} · {docs:,} documents",
                fontsize=6.6, color=MUTED, va="center")

    # ---------------------------------------------------------- tool layer
    tl_y = top - (rows_per_col - 1) * row_gap - 0.092
    ax.plot([L, R], [tl_y + 0.050, tl_y + 0.050], color=RULE, linewidth=0.9)
    ax.text(L, tl_y + 0.026, "On-demand tool sources",
            fontsize=9.8, fontweight="bold", color=INK, va="center")
    ax.text(L + 0.262, tl_y + 0.026,
            "queried live, nothing pre-indexed, so no share can be assigned",
            fontsize=7.4, color=MUTED, va="center")

    gap = 0.012
    card_w = (W - gap * 3) / 4
    for i, (name, sub) in enumerate(TOOLS):
        cx = L + i * (card_w + gap)
        ax.add_patch(Rectangle((cx, tl_y - 0.086), card_w, 0.078,
                               facecolor="#F2F5F7", edgecolor="#C9D2D7",
                               linewidth=0.8, zorder=2))
        ax.text(cx + card_w / 2, tl_y - 0.023, name, ha="center", va="center",
                fontsize=7.8, fontweight="bold", color=INK)
        ax.text(cx + card_w / 2, tl_y - 0.055, sub, ha="center", va="center",
                fontsize=6.4, color=MUTED)

    # ---------------------------------------------------------- footnote
    ax.text(L, 0.212,
            "Single snapshot: kb_sag2.sqlite rebuilt 2026-12-12 with the full loader "
            "set, so CNKI and VirusHostDB now carry a passage share.",
            fontsize=6.6, color=MUTED, va="center")
    ax.text(L, 0.178,
            f"Platform card still reads {CARD_PASSAGES:,} passages / {CARD_DOCS:,} "
            "documents over 6 corpora; its document figure counts reference records "
            "and excludes CNKI.",
            fontsize=6.6, color=MUTED, va="center")
    ax.text(L, 0.144,
            "Papers holds 32,861 documents here because "
            "src/knowledge/literature_tracker/web/data_17cats is missing from this checkout.",
            fontsize=6.6, color=MUTED, va="center")

    stem = OUT / "rag_corpus_sources"
    fig.savefig(stem.with_suffix(".png"), dpi=300, facecolor="white")
    fig.savefig(stem.with_suffix(".pdf"), facecolor="white",
                metadata={"Title": "RAG knowledge-base composition", "Author": "PVDP"})
    fig.savefig(stem.with_suffix(".svg"), facecolor="white",
                metadata={"Title": "RAG knowledge-base composition"})
    plt.close(fig)

    payload = {
        "generated": "2026-12-12",
        "snapshot": "kb_sag2.sqlite rebuilt 2026-12-12 (sag2_pilot.py --build)",
        "indexed_corpora": [
            {"name": n, "passages": p, "share_pct": round(p / PASS_TOTAL * 100, 1),
             "documents": d, "description": s}
            for n, p, _c, d, s in CORPORA
        ],
        "indexed_totals": {"passages": PASS_TOTAL, "documents": DOC_TOTAL},
        "on_demand_tools": [{"name": n, "scope": s} for n, s in TOOLS],
        "platform_card": {"documents": CARD_DOCS, "passages": CARD_PASSAGES,
                          "source": "https://39.106.101.94 Knowledge RAG card"},
        "loaders": ["_load_ictv", "_load_dpv", "_load_country_regs", "_load_viroid",
                    "_load_papers", "_load_antivirals", "_load_cnki",
                    "_load_virus_host"],
        "not_wired": {
            "viralzone": {
                "path": "pv_rag/rag-db/viralzone_rag_db/md (131 md)",
                "reason": "the dump is animal-virus genera plus protein-function "
                          "entries (capping, polymerase, protease). No plant virus "
                          "family or genus page is present and several titles failed "
                          "to parse, so indexing it would only dilute plant-virus "
                          "recall. Needs a fresh crawl of the plant virus pages.",
            }
        },
        "caveats": [
            "ViroidDB: 161 species-level titles produce 36,003 passages (224 each); "
            "the 9,691 the card quotes is the JSON record count, not a document count.",
            "Papers: src/knowledge/literature_tracker/web/data_17cats is absent from this "
            "checkout, so 32,861 documents load instead of the 36,813 the card quotes.",
            "Papers titles include ~101 rows whose title failed to parse (BOM or a bare "
            "'The'), so that document count is very slightly optimistic.",
            "77 of the 1,184 VirusHostDB entries are viruses rather than plants "
            "(satellite / dependent-virus pages); they are labelled "
            "'Virus-associated entry' instead of 'Host plant'.",
        ],
    }
    (OUT / "rag_corpus_sources.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print("wrote", stem.with_suffix(".png"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
