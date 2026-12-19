# -*- coding: utf-8 -*-
"""Build a balanced markdown corpus for easy-dataset QA generation.

Reads the SAG2 SQLite passage index (D:/acdrun/kb_sag2.sqlite) and writes four
markdown files (DPV / ICTV / CountryRegs / Papers), 120 sections each, plus a
JSON manifest mapping section IDs to source metadata (for retrieval evaluation).

Usage:
    python src/knowledge/rag/build_eval_corpus.py [--per-source 120]
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

DB = Path("D:/acdrun/kb_sag2.sqlite")
OUT = Path("D:/acdrun/eval_corpus")
SOURCES = ["DPV", "ICTV", "CountryRegs", "Papers"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-source", type=int, default=120)
    ap.add_argument("--min-chars", type=int, default=400)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    random.seed(42)

    con = sqlite3.connect(DB)
    manifest = {}
    for source in SOURCES:
        rows = con.execute(
            "SELECT rowid, title, section, text FROM passages WHERE source=? AND length(text)>=?",
            (source, args.min_chars)).fetchall()
        # content-quality gate: drop reference lists, keep informative sections
        def keep(r):
            title, section, text = str(r[1]), str(r[2] or ""), str(r[3])
            low = text.lower()
            if source == "DPV":
                if re.search(r"references? list|bibliograph", (section + " " + text[:200]).lower()):
                    return False
                if len(re.findall(r"(Journal|Virology|Phytopathology|Plant Disease)", text)) > 3:
                    return False
                return True
            if source == "Papers":
                return ("virus:" in low or "abstract" in low or "host:" in low) and "journal:" in low
            if source == "CountryRegs":
                return bool(re.search(r"pest|quarantine|phytosanit|import|regulated", low))
            return True
        rows = [r for r in rows if keep(r)]
        # one passage per title first, then fill randomly
        by_title = defaultdict(list)
        for r in rows:
            by_title[r[1]].append(r)
        titles = sorted(by_title)
        random.shuffle(titles)
        picked = []
        for t in titles:
            picked.append(random.choice(by_title[t]))
            if len(picked) >= args.per_source:
                break
        if len(picked) < args.per_source:
            chosen = {id(p) for p in picked}
            rest = [r for r in rows if id(r) not in chosen]
            random.shuffle(rest)
            picked.extend(rest[: args.per_source - len(picked)])

        lines = ["# %s — evaluation corpus\n" % source,
                 "Sections are independent documents for question generation.\n"]
        for i, (rid, title, section, text) in enumerate(picked, 1):
            sid = "%s-%03d" % (source, i)
            manifest[sid] = {"source": source, "title": title, "section": section,
                             "rowid": rid}
            lines.append("\n## %s | %s | %s\n\n%s\n" % (sid, title, section or "-", text.strip()))
        (OUT / ("%s.md" % source.lower())).write_text("".join(lines), encoding="utf-8")
        print(source, len(picked), "sections", flush=True)

    (OUT / "manifest.json").write_text(json.dumps({
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "note": "Section id -> source metadata; use as ground-truth anchors for retrieval evaluation.",
        "sections": manifest,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    con.close()
    print("written to", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
