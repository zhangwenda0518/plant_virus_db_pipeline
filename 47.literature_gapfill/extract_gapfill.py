"""extract_gapfill.py

Stage 3 of the literature gap-fill pipeline: turn a paper-fetch body.md into structured
gap-fill claims with an explicit evidence level.

Design rule
-----------
Nothing is asserted from a genus-level statement. Plant virus papers routinely write
"Cytorhabdoviruses are transmitted by aphids" (a statement about the genus) right next to
"This virus was transmitted by X" (a statement about the species). Merging the two is how
databases acquire wrong vector records, so every extracted item carries a level:

    direct      the sentence names this virus (or its abbreviation) AND a vector/host action
    genus       the sentence is about the genus/family, not this virus
    uncertain   a vector or host is named but the relation is not stated

Output is a JSON record intended for human review, not for direct ingestion.

Usage
-----
    python extract_gapfill.py --body <body.md> --virus "Goji cytorhabdovirus A" --out out.json
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

SYMPTOM_TERMS = [
    "symptom", "crinkle", "crinkled", "mosaic", "chloros", "chlorotic", "necros",
    "mottle", "stunt", "yellow", "curl", "vein clearing", "ringspot", "blister",
    "puckering", "distortion", "wilt", "leaf curl", "fleck", "streak", "dwarf",
]
# A named symptom is strong evidence that the panel is a photograph of a diseased plant.
# The bare word "symptom" is not: pathway models and expression figures routinely promise
# to "explain the symptoms", so weak hits only count when a healthy/mock/inoculated
# contrast sits in the same caption.
SYMPTOM_STRONG = [
    "mosaic", "chloros", "necros", "mottle", "stunt", "curl", "crinkle", "pucker",
    "blister", "fleck", "streak", "dwarf", "wilt", "yellowing", "ringspot",
    "vein clearing", "distortion", "malformation", "shoot", "stunting",
]
SYMPTOM_CONTRAST = [
    "healthy", "mock", "mock-inoculated", "uninoculated", "inoculated", "infected",
    "virus-infected", "non-infected", "control plant", "symptomatic", "asymptomatic",
]
# Captions that contain a symptom word but are diagrams, not photographs. Without this,
# "Schematic of MYMIV DNA A and three hpRNAi constructs ... symptoms" counts as a photo,
# and so does "Model of BSL6-mediated interference ...".
FIGURE_NEGATIVE = [
    "schematic", "phylogenetic", "maximum likelihood", "genome organization",
    "genomic organization", "alignment", "domain architecture", "construct",
    "vector map", "plasmid", "workflow", "pipeline", "sds-page", "western blot",
    "northern blot", "qpcr", "rt-pcr", "gel electrophoresis", "model of",
    "pathway", "biosynthe", "diagram", "illustration", "schematic diagram",
    "expression profile", "relative expression", "transcript level", "transcriptome",
    "protein structure", "three-dimensional", "predicted structure", "docking",
    "growth curve", "experimental design", "rating scale", "scoring scale",
    "distribution map", "schematic representation", "hypothetical",
]
VECTOR_TERMS = [
    "aphid", "whitefly", "leafhopper", "planthopper", "thrips", "mite", "psyllid",
    "beetle", "mealybug", "nematode", "fungus", "midge", "bug", "insect",
]
TRANSMIT_PAT = re.compile(
    r"\b(transmitted by|transmission by|vector(?:s)? (?:is|are|include)|"
    r"transmitted through|spread by|carried by)\b", re.I)
HOST_LATIN = re.compile(r"\b([A-Z][a-z]{3,})\s+([a-z][a-z\-]{2,})\b")
# Nearly every virus name contains a symptom word: Bamboo mosaic virus, wheat yellow mosaic
# virus, Sugarcane streak mosaic virus. Grading captions without stripping the virus name
# first turns every mention of the pathogen into a false symptom hit.
VIRUS_NAME_PAT = re.compile(
    r"\b(?:\w+[\s\-]){0,3}(?:mosaic|mottle|streak|chlorotic|chlorosis|curl|necrotic|necrosis|"
    r"stunt|dwarf|ringspot|yellowing|yellow)[\s\-](?:\w+[\s\-]){0,2}"
    r"(?:virus|viruses|disease|diseases)\b", re.I)
ITALIC_HOST = re.compile(r"[\*_]([A-Z][a-z]{2,})\s+([a-z][a-z\-]{2,})[\*_]")
CAPTION_PAT = re.compile(r"^\*\*(?:figure|fig\.?)\s*(\d{1,3})\s*[\.\:\-]?\s*\*\*", re.I)
IMG_PAT = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")
NOT_HOST = {
    "figure", "table", "supplementary", "the", "this", "these", "that", "china",
    "nucleotides", "protein", "virus", "viruses", "genome", "sequence", "analysis",
    "abstract", "introduction", "discussion", "results", "methods", "frontiers",
    "phylogenetic", "genomic", "schematic", "conserved", "complementary", "healthy",
    "plants", "plant", "infected", "symptomatic", "diseased", "nucleotide", "amino",
    "open", "reading", "frame", "multiple", "alignment", "tree", "trees", "domain",
    "domains", "terminal", "organisation", "organization", "panel", "panels", "scale",
    "bar", "red", "blue", "green", "black", "arrows", "arrow", "dotted", "line",
}


def scrub_pathogen(caption_low: str, names: list[str]) -> str:
    """Remove the virus name from a caption before grading it.

    "Bamboo mosaic virus" is a name, not a symptom; without this every figure in a paper
    about it looks like a symptom photograph.
    """
    out = caption_low
    for name in names:
        if not name:
            continue
        out = out.replace(name.lower(), " ")
        parts = [p for p in re.split(r"\s+", name.lower()) if len(p) > 3]
        if parts:
            out = re.sub("|".join(re.escape(p) for p in parts), " ", out)
    out = VIRUS_NAME_PAT.sub(" ", out)
    return re.sub(r"\s+", " ", out)


def figure_tier(caption_low: str) -> str | None:
    """Grade a figure caption as a symptom-photo candidate.

    Returns 'high', 'mixed', 'weak' or None.

    Composite figures are the hard case: a single Figure 5 can hold a Y2H panel, a blot and
    one photograph of a diseased leaf. Treating any diagram word as disqualifying threw
    those away, so a caption that names a symptom *and* describes a diagram is kept as
    'mixed' for a person to look at, while a clean symptom caption counts as 'high'.
    """
    is_diagram = any(n in caption_low for n in FIGURE_NEGATIVE)
    has_strong = any(t in caption_low for t in SYMPTOM_STRONG)
    has_weak = any(t in caption_low for t in SYMPTOM_TERMS)
    has_contrast = any(t in caption_low for t in SYMPTOM_CONTRAST)
    if has_strong and not is_diagram:
        return "high"
    if has_strong and is_diagram:
        return "mixed"
    if has_weak and has_contrast and not is_diagram:
        return "weak"
    return None


def figure_is_symptom(caption_low: str) -> bool:
    """True for anything worth showing a reviewer."""
    return figure_tier(caption_low) is not None


def sentences(block: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z(])", block)
    return [p.strip() for p in parts if len(p.strip()) > 30]


def load_body(path: Path) -> tuple[str, dict]:
    text = path.read_text(encoding="utf-8")
    meta = {}
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end > 0:
            for line in text[3:end].splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip()] = v.strip().strip('"')
            text = text[end + 4:]
    return text, meta


def detect_license(text: str) -> str:
    """Best-effort read of the article licence from the body text.

    The TDM licence block that publishers expose to crawlers says nothing about reuse, so
    this looks for an explicit Creative Commons statement or a copyright line instead.
    Anything it cannot find is left blank for a person to check on the article page.
    """
    head = text[:20000]
    m = re.search(r"creative commons attribution[^\n.]{0,60}", head, re.I)
    if m:
        return m.group(0).strip()[:80]
    m = re.search(r"\bCC[ -]BY(?:[ -](?:NC|ND|SA))?(?:[ -]\d\.\d)?\b", head)
    if m:
        return m.group(0).strip()
    if re.search(r"all rights reserved", head, re.I):
        return "all rights reserved"
    m = re.search(r"©\s*\d{4}[^\n]{0,60}", head)
    if m:
        return m.group(0).strip()[:80]
    return ""


def extract(body: Path, virus: str, abbr: str | None) -> dict:
    text, meta = load_body(body)
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]

    names = [n for n in [virus, abbr] if n]
    name_pat = re.compile("|".join(re.escape(n) for n in names), re.I) if names else None

    symptom_items, host_items, vector_items, figures = [], [], [], []
    n_caption = 0
    skip_caption = False

    for i, block in enumerate(blocks):
        m = CAPTION_PAT.match(block)
        if m:
            n_caption += 1
            # The image may sit before the caption (Springer: image -> "**Figure 1.**" -> text)
            # or after it (Frontiers: "**Figure 1**" -> text -> image), so search both ways.
            caption = ""
            for j in (i + 1, i + 2):
                if j < len(blocks) and not IMG_PAT.search(blocks[j]) and len(blocks[j]) > 20:
                    caption = blocks[j]
                    break
            asset = ""
            for j in (i - 2, i - 1, i + 1, i + 2, i + 3):
                if 0 <= j < len(blocks):
                    hit = IMG_PAT.search(blocks[j])
                    if hit:
                        asset = hit.group(1)
                        break
            low = caption.lower()
            tier = figure_tier(scrub_pathogen(low, names))
            if tier:
                figures.append({
                    "figure": f"Figure {m.group(1)}",
                    "caption": caption[:600],
                    "asset": asset,
                    "tier": tier,
                    "symptom_related": True,
                })
            skip_caption = True
            continue

        if skip_caption:
            # the block right after "**Figure N**" is the caption, not prose
            skip_caption = False
            continue

        for sent in sentences(block):
            low = sent.lower()
            mentions_virus = bool(name_pat and name_pat.search(sent))
            if any(t in low for t in SYMPTOM_TERMS):
                symptom_items.append({"sentence": sent[:500], "virus_named": mentions_virus})
            hosts = [f"{a} {b}" for a, b in ITALIC_HOST.findall(sent)
                     if a.lower() not in NOT_HOST and b.lower() not in NOT_HOST]
            bare = []
            if not hosts and not sent.lower().startswith(("figure", "the ")):
                bare = [f"{a} {b}" for a, b in HOST_LATIN.findall(sent)
                        if a.lower() not in NOT_HOST and b.lower() not in NOT_HOST]
            if hosts or bare:
                host_items.append({"hosts": sorted(set(hosts)), "bare": sorted(set(bare)),
                                   "sentence": sent[:400], "virus_named": mentions_virus})
            if any(v in low for v in VECTOR_TERMS):
                if TRANSMIT_PAT.search(sent):
                    level = "direct" if mentions_virus else "genus"
                else:
                    level = "uncertain"
                vector_items.append({
                    "level": level,
                    "vector_terms": sorted({v for v in VECTOR_TERMS if v in low}),
                    "sentence": sent[:600],
                    "virus_named": mentions_virus,
                })

    host_counter: dict[str, int] = {}
    host_virus_linked: dict[str, int] = {}
    for h in host_items:
        for name in h.get("hosts") or []:
            host_counter[name] = host_counter.get(name, 0) + 1
            if h["virus_named"]:
                host_virus_linked[name] = host_virus_linked.get(name, 0) + 1

    return {
        "source": {
            "body": str(body),
            "title": meta.get("title", ""),
            "doi": meta.get("doi", ""),
            "journal": meta.get("journal", ""),
            "license": meta.get("license", "") or detect_license(text),
        },
        "virus": virus,
        "n_figure_captions": n_caption,
        "symptom_sentences": symptom_items,
        "symptom_figures": figures,
        "host_candidates": [
            {"name": n, "mentions": c, "same_sentence_as_virus": host_virus_linked.get(n, 0)}
            for n, c in sorted(host_counter.items(), key=lambda kv: -kv[1])
        ],
        "host_sentences": host_items,
        "vector_items": vector_items,
        "review_notes": [
            "host_candidates ranks italicised binomials by how often they appear; the host of a "
            "virus is often stated in a different sentence from the virus name, so "
            "same_sentence_as_virus is a hint, not a criterion.",
            "vector_items with level=genus describe the genus or family, not this virus. "
            "level=uncertain means a vector was mentioned without a transmission statement.",
            "symptom_figures are candidates by caption only; open the asset before reuse. "
            "Check the article license before republishing any image.",
        ],
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--body", required=True)
    ap.add_argument("--virus", required=True)
    ap.add_argument("--abbr", default=None)
    ap.add_argument("--out", default="extraction.json")
    args = ap.parse_args()

    rec = extract(Path(args.body), args.virus, args.abbr)
    Path(args.out).write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {args.out}")
    print(f"  symptom sentences : {len(rec['symptom_sentences'])}")
    print(f"  symptom figures   : {len(rec['symptom_figures'])}")
    print(f"  host candidates   : {rec['host_candidates'][:5]}")
    levels: dict[str, int] = {}
    for v in rec["vector_items"]:
        levels[v["level"]] = levels.get(v["level"], 0) + 1
    print(f"  vector items      : {levels}")


if __name__ == "__main__":
    main()
