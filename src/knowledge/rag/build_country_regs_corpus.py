# -*- coding: utf-8 -*-
"""Build the CountryRegs markdown corpus for the knowledge base.

Reads the mirrored national regulation documents (data/site/country_files_mirror.json),
extracts text (PDF/DOCX/HTML) and writes one .md per document into
src/knowledge/rag/databases/country_regs_md/ with country/source metadata.

Usage:
    python src/knowledge/rag/build_country_regs_corpus.py [--max-chars 60000]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(ROOT / "src/knowledge/quarantine_registry"))

from extract_country_virus_mentions import read_text  # noqa: E402

MANIFEST = ROOT / "data" / "site" / "country_files_mirror.json"
OUT = ROOT / "src/knowledge/rag" / "databases" / "country_regs_md"
MIRROR = Path("D:/acdrun/country_mirror")


def slug(s: str) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", s or "unknown").strip("._")
    return s[:80] or "unknown"


def clean(text: str) -> str:
    text = text.replace("\x00", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-chars", type=int, default=60000)
    ap.add_argument("--manifest", default=str(MANIFEST))
    ap.add_argument("--mirror", default=str(MIRROR))
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--existing-dir", default=str(OUT),
                    help="skip source_urls already present in this corpus dir")
    ap.add_argument("--min-chars", type=int, default=200)
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    docs = [d for d in manifest["documents"] if d["status"] == "ok"]
    mirror = Path(args.mirror)
    out = Path(args.out)
    existing = set()
    exdir = Path(args.existing_dir)
    if exdir.exists():
        for f in exdir.glob("*.md"):
            head = f.read_text(encoding="utf-8", errors="replace")[:1200]
            m = re.search(r"Source URL:\s*(\S+)", head)
            if m:
                existing.add(m.group(1))
    out.mkdir(parents=True, exist_ok=True)

    written = skipped = 0
    total_chars = 0
    for d in docs:
        src = mirror / d["local_path"]
        if not src.exists():
            skipped += 1
            continue
        if d.get("source_url") in existing:
            skipped += 1
            continue
        text = clean(read_text(src))[: args.max_chars]
        if len(text) < args.min_chars:
            ocr = Path(str(src) + ".ocr.txt")
            if ocr.exists():
                text = clean(ocr.read_text(encoding="utf-8", errors="replace"))[: args.max_chars]
        if len(text) < args.min_chars:
            skipped += 1
            continue
        stem = Path(d["local_path"]).stem
        digest = (d.get("sha256") or "")[:8] or str(abs(hash(d.get("source_url") or stem)))[:8]
        name = "%s__%s__%s.md" % (slug(d["country"]), slug(stem), digest)
        header = (
            "# %s — %s\n\n"
            "- Country/Region: %s\n"
            "- Document kind: %s\n"
            "- Source URL: %s\n"
            "- Mirrored file: %s\n"
            "- Virus: %s\n"
            "- Date: %s\n\n"
            "---\n\n" % (d["country"], d.get("title") or stem, d["country"],
                          d["kind"], d["source_url"], d["local_path"],
                          d.get("virus") or "", d.get("date") or "")
        )
        (out / name).write_text(header + text + "\n", encoding="utf-8")
        written += 1
        total_chars += len(text)
        if written % 50 == 0:
            print("written", written, flush=True)

    print("country_regs_md: written", written, "skipped", skipped,
          "chars", total_chars, "dir", out, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
