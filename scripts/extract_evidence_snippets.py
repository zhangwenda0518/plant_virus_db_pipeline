"""extract_evidence_snippets.py

Pull the few paragraphs in each paper that could plausibly state this virus's symptoms, so a
model can judge attribution without reading 1,491 full texts.

The reading problem is not volume, it is locality: a symptom statement sits in the results or
discussion, usually within a paragraph that names the virus. Cutting that paragraph out and
keeping one sentence either side preserves the context needed to tell "caused by this virus"
from "unlike the other virus in this plant".

Output is one JSONL row per species: the candidate snippets, each with its nearest virus mention.

Usage:
    python extract_evidence_snippets.py
    python extract_evidence_snippets.py --max-snippets 4 --batch 0/4
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/knowledge/literature_gapfill"))
import extract_gapfill as EX  # noqa: E402

GAP = ROOT / "src/knowledge/literature_gapfill"
TASKS = GAP / "symptom_tasklist.json"
OUT = GAP / "symptom_evidence.jsonl"

CAUSAL = re.compile(
    r"\b(caus|induc|produc|exhibit|develop|show|display|characteri[sz]|associated|"
    r"symptom|infect|isolat|survey|sample)", re.I)


def scrub(text: str, virus: str) -> str:
    out = text
    for token in [virus, virus.split()[0] if virus.split() else ""]:
        if len(token) > 6:
            out = re.sub(re.escape(token), " ", out, flags=re.I)
    return re.sub(
        r"\b(?:[A-Z][a-z]+\s+){0,3}(?:yellow\s+)?(?:leaf\s+)?"
        r"(?:mosaic|mottle|curl|streak|necrotic|chlorotic|ringspot|stunt|latent|cryptic)\s+virus\b",
        " ", out, flags=re.I)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-snippets", type=int, default=4)
    ap.add_argument("--batch", default="0/1", help="shard as i/n")
    args = ap.parse_args()

    idx, total = (int(x) for x in args.batch.split("/"))
    tasks = json.loads(TASKS.read_text(encoding="utf-8"))[idx::total]
    print(f"slicing {len(tasks)} species (batch {idx}/{total})")

    with OUT.open("w", encoding="utf-8") as fh:
        for t in tasks:
            body = Path(t["body_path"])
            virus = t["virus"]
            if not body.exists():
                continue
            text, meta = EX.load_body(body)
            blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
            snippets = []
            seen = set()
            for i, b in enumerate(blocks):
                if EX.CAPTION_PAT.match(b) or b.startswith("#"):
                    continue
                clean = scrub(b, virus)
                if not any(term in clean.lower() for term in EX.SYMPTOM_TERMS):
                    continue
                has_name = bool(re.search(re.escape(virus), b, re.I))
                if not has_name and not CAUSAL.search(clean):
                    continue
                snippet = " ".join(blocks[max(0, i - 1):i + 2])
                snippet = re.sub(r"\s+", " ", snippet)[:900]
                key = snippet[:120]
                if key in seen:
                    continue
                seen.add(key)
                snippets.append({"named": has_name, "text": snippet})
                if len(snippets) >= args.max_snippets:
                    break
            if not snippets:
                continue
            fh.write(json.dumps({
                "virus": virus,
                "family": t.get("family", ""),
                "doi": t.get("doi", ""),
                "title": meta.get("title", "")[:140],
                "mentions": t.get("mentions", 0),
                "snippets": snippets,
            }, ensure_ascii=False) + "\n")

    n = sum(1 for _ in OUT.open(encoding="utf-8"))
    print(f"wrote {OUT.name}: {n} species with candidate snippets")


if __name__ == "__main__":
    main()
