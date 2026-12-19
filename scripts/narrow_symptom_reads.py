"""narrow_symptom_reads.py

Keep only the queued papers that could plausibly describe symptoms.

Of 165 queued papers, 78 are detection, sequencing or pest-categorisation papers: their titles
never promise a symptom and reading them cannot produce one. Dropping them removes half the
reading without losing evidence, and trims each remaining snippet so a model can work through the
list in a couple of passes.

Usage:
    python narrow_symptom_reads.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src/knowledge/literature_gapfill" / "symptom_evidence.jsonl"
OUT = ROOT / "src/knowledge/literature_gapfill" / "symptom_evidence_narrow.jsonl"

POSITIVE = re.compile(r"symptom|disease|chloro|mosaic|mottle|necros|stunt|curl|yellow|"
                      r"decline|affect|infect|isolat|characteri|identif|novel|first report", re.I)
DIAGNOSTIC = re.compile(r"detection|diagnos|microarray|primer|sequencing|virome|metagenom|"
                        r"categorisation|categorization|taxonom|phylogen|diversity|survey", re.I)
SURE_SYMPTOM = re.compile(r"symptom|disease|mosaic|mottle|chloro|necros", re.I)


def main() -> None:
    rows = [json.loads(l) for l in SRC.read_text(encoding="utf-8").splitlines() if l.strip()]
    kept = []
    for r in rows:
        t = r.get("title") or ""
        if DIAGNOSTIC.search(t) and not SURE_SYMPTOM.search(t):
            continue
        if not POSITIVE.search(t):
            continue
        snippets = []
        for s in r["snippets"][:2]:
            snippets.append({"named": s["named"], "text": s["text"][:520]})
        if not snippets:
            continue
        kept.append({**r, "snippets": snippets})

    OUT.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in kept) + "\n",
                   encoding="utf-8")
    print(f"queued {len(rows)} -> kept {len(kept)}")
    print(f"total snippet chars: {sum(len(s['text']) for r in kept for s in r['snippets'])}")
    print(f"wrote {OUT.name}")


if __name__ == "__main__":
    main()
