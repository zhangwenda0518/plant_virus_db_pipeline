"""pdf_figure_link.py

Bridge between extract-paper-images output and the gap-fill pipeline.

extract-paper-images exports figures from a PDF as `page{N}_fig{K}.<ext>` and knows nothing
about what those figures show. The caption that says "Figure 1. Plants showing symptoms..."
lives in the PDF layout, not in the filename.

Why layout, not text search
---------------------------
Naive text matching fails on real papers: the string "Figure 1A" appears dozens of times in
the body as a cross-reference, and grabbing 400 characters after it yields正文, not captions.
So this script reproduces the extractor's own enumeration (page -> get_images(full=True) ->
same size/byte filters), resolves each surviving xref to its rect on the page, and then takes
the text block sitting just below that rect as the caption. Text search is only a fallback.

Usage
-----
    python pdf_figure_link.py --pdf paper.pdf --images-dir extracted/ --out linked.json
    python pdf_figure_link.py --pdf paper.pdf --auto-extract --rename --out linked.json

Output: JSON (one record per exported image) + TSV for review + optional renamed copies
`figNN_<symptom|other>.<ext>`.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

try:
    import pymupdf as fitz  # PyMuPDF >= 1.24 exposes the pymupdf name
except ImportError:  # pragma: no cover
    import fitz

sys.path.insert(0, str(Path(__file__).resolve().parent))
from extract_gapfill import SYMPTOM_TERMS  # noqa: E402

IMAGE_PAT = re.compile(r"^page(\d+)_fig(\d+)\.(jpe?g|png|tif{1,2}|webp)$", re.I)
CAPTION_START = re.compile(r"(?i)^\s*(?:figure|fig\.?)\s*(\d{1,3})\b")
ORGAN_TERMS = [
    "leaf", "leaves", "fruit", "stem", "root", "flower", "seed", "tuber", "bulb",
    "petiole", "shoot", "seedling", "plant",
]
NEGATIVE = [
    "phylogenetic", "maximum likelihood", "schematic", "genome organization",
    "alignment", "domain", "primer", "gel", "workflow", "pipeline", "structure of",
]
MIN_W, MIN_H, MIN_BYTES = 200, 200, 5000
DEFAULT_EXTRACTOR = Path(
    r"C:\Users\17711\.hanako\skills\extract-paper-images\scripts\extract_images.py")


def page_image_boxes(pdf: Path) -> dict[tuple[int, int], dict]:
    """Reproduce the extractor's enumeration and return {(page, index): {w,h,bytes,rect}}."""
    doc = fitz.open(pdf)
    out: dict[tuple[int, int], dict] = {}
    for pno in range(len(doc)):
        page = doc[pno]
        for idx, img in enumerate(page.get_images(full=True), start=1):
            xref = img[0]
            try:
                base = doc.extract_image(xref)
            except Exception:
                continue
            if not base:
                continue
            w, h = base.get("width", 0), base.get("height", 0)
            n = len(base.get("image") or b"")
            if w < MIN_W or h < MIN_H or n < MIN_BYTES:
                continue
            try:
                rects = page.get_image_rects(xref)
            except Exception:
                rects = []
            out[(pno + 1, idx)] = {"w": w, "h": h, "bytes": n,
                                   "rect": rects[0] if rects else None}
    doc.close()
    return out


def blocks_below(pdf: Path, page_no: int, rect, max_gap: float = 90.0) -> str:
    """Text blocks that sit under the image and overlap it horizontally."""
    doc = fitz.open(pdf)
    page = doc[page_no - 1]
    blocks = page.get_text("blocks")
    doc.close()
    if rect is None:
        return ""
    cands = []
    for b in blocks:
        x0, y0, x1, y1, text = b[0], b[1], b[2], b[3], (b[4] or "")
        if len(text.strip()) < 20:
            continue
        if y0 < rect.y1 - 8 or y0 > rect.y1 + max_gap:
            continue
        if x1 < rect.x0 or x0 > rect.x1:  # no horizontal overlap
            continue
        cands.append((y0, text.strip()))
    cands.sort(key=lambda t: t[0])
    if not cands:
        return ""
    # only the first block under the image is the caption; merging further blocks pulls in
    # body text and contaminates the symptom keyword match
    return re.sub(r"\s+", " ", cands[0][1])[:600]


def caption_by_search(pdf_text: str, page_no: int, pages: dict[int, str]) -> str:
    """Fallback: a caption must start a line with 'Figure N', not appear mid-sentence."""
    text = pages.get(page_no, "") or pdf_text
    for line in text.splitlines():
        if CAPTION_START.match(line) and len(line.strip()) > 25:
            return line.strip()[:600]
    return ""


def classify(caption: str) -> tuple[bool, list[str], list[str]]:
    low = caption.lower()
    sym = sorted({t for t in SYMPTOM_TERMS if t in low})
    org = sorted({t for t in ORGAN_TERMS if t in low})
    negative = any(k in low for k in NEGATIVE)
    return (bool(sym) and not negative and bool(caption), sym, org)


def run_extractor(pdf: Path, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, str(DEFAULT_EXTRACTOR), str(pdf), str(out_dir),
           str(out_dir / "index.md")]
    print("running:", " ".join(cmd))
    subprocess.run(cmd, check=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--images-dir", default=None)
    ap.add_argument("--auto-extract", action="store_true")
    ap.add_argument("--out", default="linked_figures.json")
    ap.add_argument("--rename", action="store_true")
    args = ap.parse_args()

    pdf = Path(args.pdf).resolve()
    img_dir = Path(args.images_dir).resolve() if args.images_dir else pdf.with_name(pdf.stem + "_figures")

    if args.auto_extract:
        run_extractor(pdf, img_dir)
    if not img_dir.exists():
        sys.exit(f"image directory not found: {img_dir}")

    files = []
    for p in list(img_dir.glob("*")) + list(img_dir.glob("images/*")):
        if p.is_file():
            m = IMAGE_PAT.match(p.name)
            if m:
                files.append((int(m.group(1)), int(m.group(2)), p))
    if not files:
        sys.exit(f"no page{{N}}_fig{{K}} images found in {img_dir}")
    files.sort()

    boxes = page_image_boxes(pdf)
    doc = fitz.open(pdf)
    pages = {i + 1: doc[i].get_text("text") for i in range(len(doc))}
    doc.close()

    records = []
    for pno, idx, path in files:
        info = boxes.get((pno, idx), {})
        caption = blocks_below(pdf, pno, info.get("rect"))
        src = "layout"
        if not caption:
            caption = caption_by_search("", pno, pages)
            src = "text-fallback" if caption else "none"
        symptom, sym_terms, org_terms = classify(caption)
        records.append({
            "file": path.name, "path": str(path), "page": pno, "ordinal": idx,
            "caption": caption, "caption_source": src,
            "symptom_related": symptom, "symptom_terms": sym_terms,
            "organ_terms": org_terms,
            "figure": (int(m.group(1)) if caption and (m := CAPTION_START.match(caption)) else None),
        })

    out = Path(args.out)
    out.write_text(json.dumps({
        "pdf": str(pdf), "images_dir": str(img_dir), "n_images": len(records),
        "n_symptom_candidates": sum(1 for r in records if r["symptom_related"]),
        "records": records,
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    tsv = out.with_suffix(".tsv")
    with tsv.open("w", encoding="utf-8", newline="") as fh:
        fh.write("file\tpage\tfigure\tsymptom_related\tsymptom_terms\tcaption_source\tcaption\n")
        for r in records:
            fh.write("\t".join([
                r["file"], str(r["page"]), str(r["figure"] or ""),
                "yes" if r["symptom_related"] else "no",
                ",".join(r["symptom_terms"]), r["caption_source"],
                (r["caption"] or "")[:240].replace("\t", " "),
            ]) + "\n")

    if args.rename:
        for r in records:
            tag = "symptom" if r["symptom_related"] else "other"
            stem = f"fig{r['figure']:02d}" if r["figure"] else f"p{r['page']:02d}i{r['ordinal']:02d}"
            src = Path(r["path"])
            (src.with_name(f"{stem}_{tag}{src.suffix}")).write_bytes(src.read_bytes())

    print(f"wrote {out} and {tsv}")
    for r in records:
        flag = "SYMPTOM" if r["symptom_related"] else "       "
        print(f"  {flag} p{r['page']:<3} fig={r['figure']}  {r['file']:<20} "
              f"[{r['caption_source']}] {r['caption'][:90]}")


if __name__ == "__main__":
    main()
