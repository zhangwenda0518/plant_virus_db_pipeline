# -*- coding: utf-8 -*-
"""Build the manuscript framework deck (overview + Figure 1-5 plans).

Run:  python -I publication/nar-compare/build_framework_ppt.py
Out:  publication/nar-compare/figures/plant_virus_framework_20261129.pptx
"""
from __future__ import annotations

import os
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

OUT = Path(__file__).resolve().parent / "figures"
OUT.mkdir(exist_ok=True)
DECK = OUT / "plant_virus_framework_20261129.pptx"

# ---------------------------------------------------------------- palette
INK = RGBColor(0x13, 0x27, 0x1D)
GREEN = RGBColor(0x1F, 0x6B, 0x4A)
GREEN_L = RGBColor(0xE8, 0xF1, 0xEA)
TEAL = RGBColor(0x1C, 0x72, 0x93)
TEAL_L = RGBColor(0xE6, 0xF1, 0xF5)
AMBER = RGBColor(0xC0, 0x8A, 0x2E)
AMBER_L = RGBColor(0xFB, 0xF1, 0xDF)
GRAY = RGBColor(0x6B, 0x7A, 0x72)
LINE = RGBColor(0xD6, 0xDE, 0xD7)
PANEL = RGBColor(0xF6, 0xF8, 0xF4)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)

FONT = "Microsoft YaHei"
W, H = 13.333, 7.5
M = 0.55


def new_deck() -> Presentation:
    prs = Presentation()
    prs.slide_width = Inches(W)
    prs.slide_height = Inches(H)
    return prs


def blank(prs):
    return prs.slides.add_slide(prs.slide_layouts[6])


def tb(slide, x, y, w, h, text, size=11, color=INK, bold=False,
       align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, spacing=1.0, italic=False):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = 0
    tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = anchor
    lines = text.split("\n")
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = spacing
        r = p.add_run()
        r.text = line
        r.font.name = FONT
        r.font.size = Pt(size)
        r.font.bold = bold
        r.font.italic = italic
        r.font.color.rgb = color
    return box


def rect(slide, x, y, w, h, fill=WHITE, line=LINE, radius=0.06, shadow=False):
    shp = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y),
                                 Inches(w), Inches(h))
    shp.adjustments[0] = radius
    shp.fill.solid()
    shp.fill.fore_color.rgb = fill
    if line is None:
        shp.line.fill.background()
    else:
        shp.line.color.rgb = line
        shp.line.width = Pt(0.75)
    shp.shadow.inherit = shadow
    _style = shp._element.find(qn("p:style"))
    if _style is not None:
        shp._element.remove(_style)
    if shp.has_text_frame:
        shp.text_frame.text = ""
    return shp


def box(slide, x, y, w, h, title, sub="", fill=WHITE, line=LINE,
        tsize=11, ssize=9, tcolor=INK, scolor=GRAY, bold=True, align=PP_ALIGN.CENTER):
    rect(slide, x, y, w, h, fill=fill, line=line)
    inner = 0.10
    tf = tb(slide, x + inner, y + inner * 0.8, w - 2 * inner, h - inner * 1.4,
            title, size=tsize, color=tcolor, bold=bold, align=align,
            anchor=MSO_ANCHOR.MIDDLE if not sub else MSO_ANCHOR.TOP)
    if sub:
        tb(slide, x + inner, y + h - 0.42, w - 2 * inner, 0.4, sub,
           size=ssize, color=scolor, align=align, anchor=MSO_ANCHOR.BOTTOM)
    return tf


def arrow(slide, x1, y1, x2, y2, color=GRAY, width=1.0, dash=False):
    from pptx.enum.shapes import MSO_CONNECTOR
    conn = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1),
                                      Inches(x2), Inches(y2))
    conn.line.color.rgb = color
    conn.line.width = Pt(width)
    ln = conn.line._get_or_add_ln()
    tail = ln.makeelement(qn("a:tailEnd"), {"type": "triangle", "w": "med", "len": "med"})
    ln.append(tail)
    if dash:
        prst = ln.makeelement(qn("a:prstDash"), {"val": "dash"})
        ln.append(prst)
    return conn


def chip(slide, x, y, w, h, text, fill=GREEN_L, line=LINE, color=INK, size=9.5, bold=False):
    box(slide, x, y, w, h, text, fill=fill, line=line, tsize=size, tcolor=color, bold=bold)


def header(slide, kicker, title, subtitle=""):
    tb(slide, M, 0.30, W - 2 * M, 0.24, kicker.upper(), size=9, color=GREEN, bold=True)
    tsize = 25 if len(title) <= 52 else (22 if len(title) <= 64 else 20)
    tb(slide, M, 0.54, W - 2 * M, 0.48, title, size=tsize, color=INK, bold=True)
    if subtitle:
        tb(slide, M, 1.06, W - 2 * M, 0.32, subtitle, size=10.5, color=GRAY)


def footer(slide, note, page):
    tb(slide, M, 7.12, W - 2 * M - 0.6, 0.22, note, size=7.5, color=GRAY)
    tb(slide, W - M - 0.5, 7.12, 0.5, 0.22, str(page), size=8, color=GRAY,
       align=PP_ALIGN.RIGHT)


def kpi(slide, x, y, w, value, label, color=GREEN):
    tb(slide, x, y, w, 0.34, value, size=17, color=color, bold=True, align=PP_ALIGN.CENTER)
    tb(slide, x, y + 0.33, w, 0.22, label, size=8, color=GRAY, align=PP_ALIGN.CENTER)


# ---------------------------------------------------------------- slide 1 title
def s_title(prs):
    s = blank(prs)
    rect(s, 0, 0, W, H, fill=RGBColor(0x0E, 0x1F, 0x17), line=None, radius=0)
    rect(s, 0, 0, 0.16, H, fill=GREEN, line=None, radius=0)
    tb(s, 1.05, 1.55, 11.2, 0.3, "MANUSCRIPT FRAMEWORK · DRAFT", size=10,
       color=RGBColor(0x9F, 0xC4, 0xB1), bold=True)
    tb(s, 1.05, 2.0, 11.4, 1.5,
       "Plant Virus Database\nfrom sequences to control decisions",
       size=38, color=WHITE, bold=True, spacing=1.05)
    tb(s, 1.05, 3.75, 10.6, 0.9,
       "A six-layer framework: sequences → profiles → control & regulation → "
       "identification → literature & AI → platform quality",
       size=13, color=RGBColor(0xC9, 0xD9, 0xD0), spacing=1.25)
    rect(s, 1.05, 4.95, 4.2, 0.02, fill=GREEN, line=None, radius=0)
    tb(s, 1.05, 5.15, 10.5, 0.9,
       "Figures 1–5 · overview and framework diagrams\n"
       "Numbers frozen from the 2026-12-07 data release",
       size=10, color=RGBColor(0x8F, 0xA8, 0x9B), spacing=1.3)
    tb(s, W - 2.2, 6.85, 1.65, 0.25, "2026-12-07", size=9,
       color=RGBColor(0x8F, 0xA8, 0x9B), align=PP_ALIGN.RIGHT)
    s.notes_slide.notes_text_frame.text = "Purpose: one deck that fixes the manuscript's figure logic before drawing final artwork. Six slides: overall movement, five user journeys, four data planes, deployment, evidence tiers, figure plan."



# ---------------------------------------------------------------- slide 2 overview
def s_overview(prs, page):
    s = blank(prs)
    header(s, "Figure 1 · overview", "One platform, four movements: source → curation → capability → delivery",
           "The plant-virus knowledge platform turns 213k GenBank records into 45+ queryable modules and six functional groups")

    # column 1 sources
    x1, y1, w1 = M, 1.62, 2.45
    rect(s, x1, y1, w1, 4.52, fill=PANEL, line=LINE)
    tb(s, x1 + 0.14, y1 + 0.12, w1 - 0.28, 0.22, "SOURCES", size=8.5, color=GREEN, bold=True)
    srcs = ["NCBI GenBank\n213,112 records", "ICTV MSL41\n2,607 ref. species",
            "EPPO · DPV\n925 + 1,230 photos", "Literature\n33,325 papers",
            "SRA · 1KP\n1,341 1KP samples", "Legal texts\n926 documents"]
    for i, t in enumerate(srcs):
        chip(s, x1 + 0.14, y1 + 0.45 + i * 0.65, w1 - 0.28, 0.56, t,
             fill=WHITE, size=8.5)
    arrow(s, x1 + w1 + 0.03, y1 + 2.2, x1 + w1 + 0.30, y1 + 2.2)

    # column 2 pipeline
    x2, w2 = x1 + w1 + 0.33, 3.05
    rect(s, x2, y1, w2, 4.52, fill=WHITE, line=LINE)
    tb(s, x2 + 0.14, y1 + 0.12, w2 - 0.28, 0.22, "CURATION", size=8.5, color=GREEN, bold=True)
    steps = [("213,112", "GenBank records\nafter plant-host filter"),
             ("8,575", "non-redundant references\n8,787 clusters · 98% ANI"),
             ("2,607", "MSL41 species\n2,603 plant-host (93.6%)"),
             ("4,726", "species with local annotations\n6,293 genome maps")]
    for i, (num, lab) in enumerate(steps):
        by = y1 + 0.45 + i * 1.02
        rect(s, x2 + 0.14, by, w2 - 0.28, 0.88, fill=GREEN_L, line=GREEN)
        tb(s, x2 + 0.26, by + 0.08, 0.95, 0.30, num, size=14, color=GREEN, bold=True)
        tb(s, x2 + 1.18, by + 0.06, w2 - 1.38, 0.78, lab, size=8.2, color=INK, spacing=1.05)
        if i < 3:
            arrow(s, x2 + w2 / 2, by + 0.88, x2 + w2 / 2, by + 1.02, color=GREEN, width=1.1)
    arrow(s, x2 + w2 + 0.03, y1 + 2.2, x2 + w2 + 0.30, y1 + 2.2)

    # column 3 six layers
    x3 = x2 + w2 + 0.33
    w3 = W - M - x3
    rect(s, x3, y1, w3, 4.52, fill=WHITE, line=LINE)
    tb(s, x3 + 0.14, y1 + 0.12, w3 - 0.28, 0.22, "CAPABILITY LAYERS", size=8.5,
       color=GREEN, bold=True)
    layers = [
        ("① Sequences & structures", "8,575 refs · 48,795 models · 6,293 genome maps"),
        ("② Virus profiles", "5,098 species · 379 diseases · 7,122 photos"),
        ("③ Control & regulation", "1,954 rules / 33 jurisdictions · 568 virus names"),
        ("④ Identification & annotation", "17 classifier DBs · 4,726 annotated species · GenBank export"),
        ("⑤ Literature & AI", "33,325 papers · 137,227 passages · R@10 0.9362"),
        ("⑥ Platform & quality", "45+ modules · 5,098×10 coverage · REST + MCP"),
    ]
    for i, (t, sub) in enumerate(layers):
        col, row = i % 2, i // 2
        bx = x3 + 0.14 + col * ((w3 - 0.28 - 0.10) / 2 + 0.10)
        by = y1 + 0.45 + row * 1.30
        bw = (w3 - 0.28 - 0.10) / 2
        rect(s, bx, by, bw, 1.14, fill=GREEN_L, line=LINE)
        tb(s, bx + 0.10, by + 0.10, bw - 0.20, 0.26, t, size=9.2, color=GREEN, bold=True)
        tb(s, bx + 0.10, by + 0.44, bw - 0.20, 0.62, sub, size=7.8, color=INK, spacing=1.08)

    # KPI strip
    strip_y = 6.30
    rect(s, M, strip_y, W - 2 * M, 0.68, fill=RGBColor(0x0E, 0x1F, 0x17), line=None)
    vals = [("8,575", "reference sequences"), ("5,098", "virus profiles"),
            ("48,795", "protein structures"), ("83,830", "primer pairs"),
            ("7,122", "symptom photos"), ("33,325", "papers")]
    cw = (W - 2 * M) / len(vals)
    for i, (v, lab) in enumerate(vals):
        kpi(s, M + i * cw, strip_y + 0.08, cw, v, lab, color=RGBColor(0x9F, 0xC4, 0xB1))
    footer(s, "Sources: data/site/NUMBERS.md; src/web/api_gateway/registry.py; module READMEs. "
              "Counts are local records, not global distributions.", page)
    s.notes_slide.notes_text_frame.text = 'Read left to right. Sources feed a four-step curation funnel; the funnel feeds six capability layers; the dark strip fixes the headline numbers. All counts are local records from the frozen 2026-11 release, not global distributions.'



# ---------------------------------------------------------------- slide 3 five layers
def s_layers(prs, page):
    s = blank(prs)
    header(s, "Figure 2 · functional framework", "Five user journeys, one entry per step",
           "Each layer is a chain of steps; every step maps to a live page, and most also to a REST dataset")

    rows = [
        ("①", "Sequences & structures", GREEN, GREEN_L,
         ["Reference sequences", "Structures", "Trends (space–time)", "Variation"],
         "8,575 refs · 48,795 models · 6,293 genome maps · 4,726 annotated species"),
        ("②", "Virus profiles", GREEN, GREEN_L,
         ["Diseases", "Transmission", "Vectors", "Hosts", "Symptoms", "Photos"],
         "379 diseases · 1,910 viruses · 2,092 triplets · 3,260 hosts · 7,122 photos"),
        ("③", "Control & regulation", AMBER, AMBER_L,
         ["Country rules", "Events", "Control measures", "Resistance genes · compounds", "Primers"],
         "1,954 rules / 33 jurisdictions · 3,048 measures · 1,697 compounds · 83,830 primers"),
        ("④", "Identification & annotation", TEAL, TEAL_L,
         ["Identify", "Annotate", "Submit"],
         "17 classifier DBs · 4,726 annotated species · table2asn / BankIt packages"),
        ("⑤", "Literature & AI", TEAL, TEAL_L,
         ["Literature", "Knowledge base", "AI Q&A"],
         "33,325 papers · 137,227 passages · 4 structured tools · citation-validated answers"),
    ]
    y = 1.52
    rh = 0.86
    for i, (num, name, col, fill, steps, note) in enumerate(rows):
        rect(s, M, y, W - 2 * M, rh, fill=fill, line=LINE)
        tb(s, M + 0.14, y + 0.12, 0.42, 0.34, num, size=16, color=col, bold=True)
        tb(s, M + 0.52, y + 0.10, 2.05, 0.30, name, size=10.5, color=INK, bold=True)
        # step chips
        sx = M + 2.62
        avail = W - M - 0.20 - sx
        gap = 0.10
        wid = min(1.62, (avail - gap * (len(steps) - 1)) / len(steps))
        for j, st in enumerate(steps):
            chip(s, sx + j * (wid + gap), y + 0.14, wid, 0.38, st,
                 fill=WHITE, line=col, color=INK, size=7.8)
        tb(s, M + 0.52, y + 0.60, W - 2 * M - 0.72, 0.26, note, size=7.6, color=GRAY)
        y += rh + 0.08

    tb(s, M, 6.34, W - 2 * M, 0.30,
       "Layer ⑥ (quality, monitoring, tools) cuts across all five journeys and is detailed in Figures 4–5.",
       size=8, color=GRAY, italic=True)
    footer(s, "Step order follows the data flow; page routes are listed in Table 1.", page)
    s.notes_slide.notes_text_frame.text = "This is the paper's functional claim: five user journeys, every step a live route. Layer 6 (quality, monitoring, tools) cuts across all five and is drawn on the next slide."



# ---------------------------------------------------------------- slide 4 data quadrants
def s_quadrants(prs, page):
    s = blank(prs)
    header(s, "Figure 3 · data-to-module map", "What each layer is built from",
           "Four data planes feed 45+ modules; the same entity is reused across pages, API and AI tools")

    quads = [
        ("Sequence plane", GREEN, GREEN_L, [
            ("213,112", "GenBank records after plant-host filter"),
            ("8,575", "non-redundant references (8,787 clusters)"),
            ("48,795", "protein structures / 4,224 species"),
            ("6,293", "genome maps / 4,726 annotated species"),
        ]),
        ("Relation plane", GREEN, GREEN_L, [
            ("1,910", "viruses with vector associations (VH ∪ WUR)"),
            ("2,092", "virus × vector × host triplets"),
            ("1,768", "unique virus × vector × host triplets"),
            ("6", "transmission modes (5 categories)"),
        ]),
        ("Disease & regulation plane", AMBER, AMBER_L, [
            ("379", "curated disease entities (512 evidence links)"),
            ("12", "control strategy categories (3,048 relations)"),
            ("1,954", "quarantine rules / 568 viruses / 33 jurisdictions"),
            ("684", "substantive control quotes (of 7,649 records)"),
        ]),
        ("Knowledge plane", TEAL, TEAL_L, [
            ("33,325", "tracked papers (13-field AI summaries)"),
            ("137,227", "RAG passages (ICTV, DPV, regulations, abstracts)"),
            ("4", "structured tools callable inside answers"),
            ("0.9362", "Recall@10 on a 596-question benchmark"),
        ]),
    ]
    cw, ch = (W - 2 * M - 0.22) / 2, 2.34
    for i, (title, col, fill, rows) in enumerate(quads):
        cx = M + (i % 2) * (cw + 0.22)
        cy = 1.60 + (i // 2) * (ch + 0.22)
        rect(s, cx, cy, cw, ch, fill=WHITE, line=LINE)
        rect(s, cx, cy, 0.09, ch, fill=col, line=None, radius=0)
        tb(s, cx + 0.24, cy + 0.12, cw - 0.44, 0.26, title, size=10.5, color=col, bold=True)
        for j, (num, lab) in enumerate(rows):
            ry = cy + 0.48 + j * 0.45
            tb(s, cx + 0.24, ry, 1.16, 0.26, num, size=11, color=INK, bold=True)
            tb(s, cx + 1.44, ry + 0.02, cw - 1.66, 0.40, lab, size=7.8, color=GRAY, spacing=1.02)

    tb(s, M, 6.62, W - 2 * M, 0.30,
       "Plane sizes are frozen to the 2026-12-07 release; vector/host figures are reported only at the merged level.",
       size=8, color=GRAY, italic=True)
    footer(s, "Coverage of each plane per species is audited in a 5,098 × 10 matrix (Figure 5).", page)
    s.notes_slide.notes_text_frame.text = 'Four data planes. Note the vector/host numbers are reported at the merged level only, per the reporting rule.'



# ---------------------------------------------------------------- slide 5 architecture
def s_arch(prs, page):
    s = blank(prs)
    header(s, "Figure 4 · system architecture", "Static pages, eleven services, one read-only gateway",
           "The site is a static shell plus independent services; all data is addressed through the same catalog")

    bands = [
        ("Clients", 1.52, [
            ("Browser", "90+ static pages\n25 homepage cards"),
            ("Dash apps", "1KP virome\nlegacy Explorer"),
            ("API clients", "curl / R / Python\n/api/v1"),
            ("LLM clients", "MCP · 13 tools + resources\nagent plan → run"),
        ], TEAL, TEAL_L),
        ("Interface", 2.64, [
            ("REST /api/v1", "72 datasets · 57 custom routes\nOpenAPI 3 · ETag · CORS"),
            ("RAG", "/query · /query/stream\ncitation check + refusal"),
            ("Agent", "deterministic plan\naudit JSONL"),
            ("Downloads", "FASTA / TSV / GFF3\nBankIt / table2asn"),
        ], GREEN, GREEN_L),
        ("Services", 3.76, [
            (":5000 primers", ":5002 RAG · :5003 literature"),
            (":5004 metabuli", ":5005 vector · :5007 SRA"),
            (":5010 gateway", ":8050 legacy · :8051 1KP"),
            (":8160 ORF", ":8170 NCBI submission"),
        ], AMBER, AMBER_L),
        ("Data", 4.88, [
            ("data/site", "TSV / JSON · 2.4 GB\nfrozen version + NUMBERS.md"),
            ("Caches", "SQLite built lazily\nper dataset"),
            ("Vector / graph", "optional PostgreSQL\n+ Qdrant (pv_rag)"),
            ("Ops", "nginx + gzip_static\n120 rpm/IP · systemd"),
        ], GRAY, PANEL),
    ]
    for title, y, items, col, fill in bands:
        tb(s, M, y + 0.06, 0.95, 0.28, title, size=8, color=col, bold=True)
        cw = (W - 2 * M - 1.05 - 0.18 * 3) / 4
        for i, (t, sub) in enumerate(items):
            bx = M + 1.05 + i * (cw + 0.18)
            rect(s, bx, y, cw, 1.00, fill=fill, line=LINE)
            tb(s, bx + 0.12, y + 0.10, cw - 0.24, 0.26, t, size=8.8, color=INK, bold=True)
            tb(s, bx + 0.12, y + 0.36, cw - 0.24, 0.58, sub, size=7.4, color=GRAY, spacing=1.08)

    tb(s, M, 6.10, W - 2 * M, 0.34,
       "Every service is independently restartable; pages degrade to static data when a service is down.\n"
       "All datasets are addressed through one read-only catalog, so a page, an API client and an LLM tool see the same numbers.",
       size=7.8, color=GRAY, italic=True)
    footer(s, "Ports and units verified on 2026-11-27 against plant-virus.conf and systemd.", page)
    s.notes_slide.notes_text_frame.text = 'Static shell plus eleven independent services. The catalog is the contract: page, API client and LLM tool see identical numbers.'



# ---------------------------------------------------------------- slide 6 evidence chain
def s_evidence(prs, page):
    s = blank(prs)
    header(s, "Figure 5 · evidence & quality", "Every claim keeps its sentence, its source and its tier",
           "Extraction never overwrites the source text; a claim is promoted only after rule gates and human audit")

    steps = [
        ("1", "Capture", "EPPO, DPV, NCBI,\nlegal texts, papers"),
        ("2", "Assertion", "quote + DOI/URL\n+ species + date"),
        ("3", "Rule gates", "species match, negation,\nG1–G7 precision gates"),
        ("4", "Tiering", "supported / candidate\n/ weak / rejected"),
        ("5", "Audit", "5,098 × 10 coverage\n+ 88.9% curation check"),
        ("6", "Surface", "badges on pages,\ntiers in API"),
    ]
    y = 1.72
    bw, gap = 1.86, 0.20
    for i, (n, t, sub) in enumerate(steps):
        x = M + i * (bw + gap)
        fill = GREEN_L if i < 4 else TEAL_L
        col = GREEN if i < 4 else TEAL
        rect(s, x, y, bw, 1.30, fill=fill, line=col)
        tb(s, x + 0.12, y + 0.08, 0.30, 0.26, n, size=13, color=col, bold=True)
        tb(s, x + 0.42, y + 0.10, bw - 0.54, 0.26, t, size=10, color=INK, bold=True)
        tb(s, x + 0.12, y + 0.46, bw - 0.24, 0.72, sub, size=7.6, color=GRAY, spacing=1.08)
        if i < len(steps) - 1:
            arrow(s, x + bw + 0.02, y + 0.65, x + bw + gap - 0.02, y + 0.65, color=col, width=1.1)

    # tier legend
    ly = 3.42
    rect(s, M, ly, W - 2 * M, 1.22, fill=WHITE, line=LINE)
    tb(s, M + 0.18, ly + 0.12, 2.0, 0.24, "EVIDENCE TIERS", size=8, color=GREEN, bold=True)
    tiers = [("supported", "verbatim sentence + direct attribution", GREEN, GREEN_L),
             ("candidate", "shared sentence or generic vector term", TEAL, TEAL_L),
             ("weak", "detection only, no transmission claim", AMBER, AMBER_L),
             ("rejected", "negation, comparison, masked name", GRAY, PANEL)]
    tw = (W - 2 * M - 2.3 - 0.18 * 3) / 4
    for i, (name, desc, col, fill) in enumerate(tiers):
        x = M + 2.28 + i * (tw + 0.18)
        rect(s, x, ly + 0.14, tw, 0.92, fill=fill, line=col)
        tb(s, x + 0.10, ly + 0.22, tw - 0.20, 0.24, name, size=9, color=col, bold=True)
        tb(s, x + 0.10, ly + 0.50, tw - 0.20, 0.50, desc, size=7.2, color=GRAY, spacing=1.05)

    # QC outcomes
    qy = 4.92
    stats = [("5,098", "species audited × 10 dimensions"),
             ("93.6%", "MSL41 plant-host coverage"),
             ("793", "evidence records (beta)"),
             ("130", "unmatched regulatory entries kept visible")]
    cw = (W - 2 * M - 0.18 * 3) / 4
    for i, (v, lab) in enumerate(stats):
        x = M + i * (cw + 0.18)
        rect(s, x, qy, cw, 0.92, fill=PANEL, line=LINE)
        tb(s, x + 0.12, qy + 0.10, cw - 0.24, 0.30, v, size=14, color=INK, bold=True)
        tb(s, x + 0.12, qy + 0.44, cw - 0.24, 0.42, lab, size=7.4, color=GRAY, spacing=1.05)

    tb(s, M, 6.08, W - 2 * M, 0.42,
       "Design rule: missing data is displayed as missing, never imputed. The same rule drives the coverage matrix, "
       "the API tiers and the page badges.",
       size=8.2, color=INK, italic=True)
    footer(s, "Gates and audit numbers: src/knowledge/disease_entities (G1–G7), src/tools/coverage_audit, src/tools/plant_insect evidence tiers.", page)
    s.notes_slide.notes_text_frame.text = 'The trust claim: every assertion keeps its sentence, source and tier. Missing data is displayed as missing, never imputed.'



# ---------------------------------------------------------------- slide 7 figure plan
def s_plan(prs, page):
    s = blank(prs)
    header(s, "Figure plan", "How the five figures map to the manuscript",
           "One figure per claim; every panel is reproducible from a frozen data release")

    cols = [("Figure", 1.05), ("Question it answers", 2.55), ("Data / artefact", 2.55),
            ("Section", 2.35), ("Status", 1.9)]
    x = M
    ty = 1.58
    for name, w in cols:
        tb(s, x, ty, w, 0.24, name.upper(), size=7.6, color=GRAY, bold=True)
        x += w
    rect(s, M, ty + 0.26, W - 2 * M, 0.012, fill=LINE, line=None, radius=0)

    rows = [
        ("Fig. 1", "What is the platform and how big is it?",
         "NUMBERS.md · registry.py · 25 homepage cards", "Introduction", "this deck"),
        ("Fig. 2", "How does a user move from sequence to decision?",
         "five-layer routes; module entry pages", "Results 1", "drafted"),
        ("Fig. 3", "Which data planes support which modules?",
         "reference / relation / disease / knowledge counts", "Results 2", "drafted"),
        ("Fig. 4", "How is it deployed and kept reproducible?",
         "11 services · REST 72 datasets · MCP 10 tools", "Methods", "drafted"),
        ("Fig. 5", "How trustworthy is each statement?",
         "G1–G7 gates · tiers · 5,098 × 10 audit", "Results 3", "drafted"),
    ]
    ry = ty + 0.40
    for i, (fig, q, data, sec, st) in enumerate(rows):
        if i % 2 == 0:
            rect(s, M, ry - 0.03, W - 2 * M, 0.70, fill=PANEL, line=None, radius=0.02)
        x = M
        tb(s, x, ry + 0.10, 1.05, 0.26, fig, size=9.5, color=GREEN, bold=True)
        x += 1.05
        tb(s, x, ry + 0.08, 2.55, 0.46, q, size=8.2, color=INK, spacing=1.05)
        x += 2.55
        tb(s, x, ry + 0.08, 2.55, 0.46, data, size=7.6, color=GRAY, spacing=1.05)
        x += 2.55
        tb(s, x, ry + 0.10, 2.35, 0.26, sec, size=8.2, color=INK)
        x += 2.35
        tb(s, x, ry + 0.10, 1.9, 0.26, st, size=8.0, color=(GREEN if st == "this deck" else GRAY),
           bold=(st == "this deck"))
        ry += 0.70

    tb(s, M, 5.55, W - 2 * M, 0.72,
       "Tables: T1 module inventory (45+ modules × dataset × rows), T2 source register (source · version · licence · "
       "retrieval date), T3 benchmark (596 questions, R@10 / MRR / citation validity).",
       size=8.2, color=INK, spacing=1.2)

    # open items
    oy = 6.18
    rect(s, M, oy, W - 2 * M, 0.72, fill=AMBER_L, line=AMBER)
    tb(s, M + 0.16, oy + 0.10, 1.9, 0.22, "BEFORE SUBMISSION", size=7.6, color=AMBER, bold=True)
    items = ["freeze the data release and re-render every number",
             "complete the route table behind Fig. 2",
             "add licence + retrieval date to the source register"]
    for i, t in enumerate(items):
        tb(s, M + 2.05 + i * 3.55, oy + 0.12, 3.35, 0.46, "· " + t, size=8.0, color=INK, spacing=1.05)
    footer(s, "Deck generated from data/site and module READMEs; regenerate with publication/nar-compare/build_framework_ppt.py.", page)
    s.notes_slide.notes_text_frame.text = 'Map of figures to sections, plus the three tables. The amber strip lists what must be closed before submission.'



def main() -> int:
    prs = new_deck()
    s_title(prs)
    s_overview(prs, 2)
    s_layers(prs, 3)
    s_quadrants(prs, 4)
    s_arch(prs, 5)
    s_evidence(prs, 6)
    s_plan(prs, 7)
    prs.save(str(DECK))
    print("saved", DECK, os.path.getsize(DECK), "bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
