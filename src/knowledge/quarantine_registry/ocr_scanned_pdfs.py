# -*- coding: utf-8 -*-
"""OCR scanned PDFs in the mirrored notification set (RapidOCR + PyMuPDF).

Some WTO notifications are scans with no text layer. For each such PDF we
render the first N pages at 180 DPI and run RapidOCR, writing a sidecar
`<file>.pdf.ocr.txt` next to the PDF. `build_country_regs_corpus.py` reads that
sidecar when normal extraction yields <200 chars.

Usage:
    python src/knowledge/quarantine_registry/ocr_scanned_pdfs.py --limit 5
    python src/knowledge/quarantine_registry/ocr_scanned_pdfs.py
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(ROOT / "src/knowledge/quarantine_registry"))
from extract_country_virus_mentions import read_text  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=str(ROOT / "data/site/virus_notifications_mirror.json"))
    ap.add_argument("--mirror", default="C:/pvdb_country_mirror_v2")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dpi", type=int, default=180)
    ap.add_argument("--max-pages", type=int, default=30)
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    import fitz
    from rapidocr_onnxruntime import RapidOCR

    docs = json.loads(Path(args.manifest).read_text(encoding="utf-8"))["documents"]
    pdfs = [d for d in docs
            if d.get("status") == "ok" and (d.get("local_path") or "").lower().endswith(".pdf")]
    mirror = Path(args.mirror)
    todo = []
    for d in pdfs:
        p = mirror / d["local_path"]
        if not p.exists():
            continue
        side = Path(str(p) + ".ocr.txt")
        if side.exists():
            continue
        if len(read_text(p).strip()) >= 200:
            continue
        todo.append((d, p, side))
    if args.limit:
        todo = todo[:args.limit]
    print("scanned pdfs to OCR:", len(todo), flush=True)
    if not todo:
        return 0

    tmp = Path(os.environ.get("TEMP", "C:/Windows/Temp")) / "pvdb_ocr"
    tmp.mkdir(parents=True, exist_ok=True)
    engine = RapidOCR()
    done = 0
    for d, p, side in todo:
        t0 = time.time()
        try:
            doc = fitz.open(str(p))
            pages = []
            for i, page in enumerate(doc):
                if i >= args.max_pages:
                    break
                png = tmp / ("%s_p%d.png" % (p.stem[:40], i))
                page.get_pixmap(dpi=args.dpi).save(str(png))
                res, _ = engine(str(png))
                pages.append("\n".join(r[1] for r in (res or [])))
                try:
                    png.unlink()
                except Exception:
                    pass
            text = "\n\n".join(pages).strip()
            side.write_text(text, encoding="utf-8")
            done += 1
            print("ok %-18s %-45s %5d chars %5.1fs" % (
                d.get("country", "")[:18], p.name[:45], len(text), time.time() - t0), flush=True)
        except Exception as exc:  # noqa: BLE001
            print("ERR %-18s %s" % (d.get("country", "")[:18], str(exc)[:100]), flush=True)
    print("ocr done", done, "of", len(todo), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
