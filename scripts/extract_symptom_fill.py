"""extract_symptom_fill.py

Mine symptom descriptions for the gap species, using two rules of different strength.

Rule A (precise): the sentence itself names the virus. Kept as high confidence.
Rule B (broad): the paper devotes itself to one virus — the species name appears five or more
times in a body with no competing species — so every symptom sentence in it belongs to that
virus even though the sentences do not repeat the name. Kept as medium confidence and flagged
for review, because a paper about one virus still quotes other diseases in passing.

Output is a candidate pool, not curated text: one row per species with the normalised symptom
vocabulary, the strongest quote, and the DOI to trace it back. Nothing is written into
symptom_table.json.

Usage:
    python extract_symptom_fill.py
    python extract_symptom_fill.py --min-mentions 5
"""

from __future__ import annotations

import argparse
import collections
import csv
import glob
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/knowledge/literature_gapfill"))
import extract_gapfill as EX  # noqa: E402

GAP = ROOT / "src/knowledge/literature_gapfill"
OUT = GAP / "symptom_fill.json"
TSV = GAP / "symptom_fill.tsv"

# English symptom term -> the paired Chinese label already used in symptom_table.json
SYM_MAP = [
    ("vein clearing", "脉明"),
    ("ringspot", "环斑"),
    ("leaf curl", "卷叶"),
    ("mosaic", "花叶"),
    ("mottle", "斑驳"),
    ("chloros", "褪绿"),
    ("yellowing", "黄化"),
    ("yellow", "黄化"),
    ("necros", "坏死"),
    ("stunt", "矮缩"),
    ("dwarf", "矮化"),
    ("curl", "卷叶"),
    ("crinkle", "皱缩"),
    ("pucker", "皱缩"),
    ("blister", "疱斑"),
    ("distortion", "畸形"),
    ("malformation", "畸形"),
    ("wilt", "萎蔫"),
    ("fleck", "斑点"),
    ("streak", "条纹"),
]
PART_MAP = [("leaf", "叶"), ("leaves", "叶"), ("stem", "茎"), ("fruit", "果"),
            ("seed", "种子"), ("root", "根"), ("flower", "花"), ("tuber", "块茎")]


# Sentences that describe a symptom in general, or across a mixed infection, cannot be tied to
# one virus. Without this filter a grapevine paper saying "all samples were infected with 2 to 12
# viruses" donates nine symptom terms to every virus in it.
BAD_CONTEXT = [
    "mixed infection", "co-infection", "coinfected", "co-infected", "2 to 12 viruses",
    "these viruses", "other viruses", "several viruses", "many viruses", "number of viruses",
    "viruses and viroids", "complex", "syndrome caused by", "in combination with",
]


# A sentence that names the virus and contains a symptom word still may not say the two are
# linked: "unlike X virus, which causes mosaic, Y virus ..." reads as a Y symptom. Requiring an
# explicit causal verb between the two is the cheapest guard that works.
SYMPTOM_VERB = re.compile(
    r"\b(caus(?:e|es|ed|ing)|induc(?:e|es|ed|ing)|produc(?:e|es|ed|ing)|exhibit(?:s|ed|ing)?|"
    r"develop(?:s|ed|ing)?|show(?:s|ed|ing)?|display(?:s|ed|ing)?|characteri[sz](?:e|es|ed|ing)|"
    r"associated with|results? in|leads? to|symptoms? (?:of|include|were|are)|affected)", re.I)

TERM_RE = re.compile(
    "|".join(re.escape(en) for en, _ in SYM_MAP), re.I)


def scrub_virus(sentence: str, virus: str) -> str:
    """Remove the virus name before looking for symptom words.

    Nearly every begomovirus is called "... leaf curl virus", so a sentence that only names the
    pathogen reads as a curl symptom. The name has to go first, exactly as in the figure-caption
    grader.
    """
    if not virus:
        return sentence
    out = sentence
    for token in [virus, virus.split()[0] if virus.split() else ""]:
        if len(token) > 6:
            out = re.sub(re.escape(token), " ", out, flags=re.I)
    # "X yellow mosaic virus" style names: drop the whole phrase including the symptom words
    out = re.sub(r"\b(?:[A-Z][a-z]+\s+){0,3}(?:yellow\s+)?(?:leaf\s+)?"
                 r"(?:mosaic|mottle|curl|streak|necrotic|chlorotic|ringspot|stunt)\s+virus\b",
                 " ", out, flags=re.I)
    return out


def linked_sentence(sentence: str) -> bool:
    """True when one sentence ties a symptom to something with a causal verb."""
    return bool(TERM_RE.search(sentence)) and bool(SYMPTOM_VERB.search(sentence))


def norm_symptoms(sentences: list[str], top_n: int = 5) -> tuple[str, str, str, str]:
    """Return (en list, cn list, symptoms_std, parts_std) from a bag of sentences.

    Terms are ranked by how many of the sentences use them, and only the strongest few survive:
    a virus with nine listed symptoms is usually a virus whose paper talked about nine viruses.
    """
    joined = " ".join(sentences).lower()
    scored: list[tuple[int, str, str]] = []
    for en, cn in SYM_MAP:
        n = sum(1 for s in sentences if en in s.lower())
        if n:
            scored.append((n, en, cn))
    scored.sort(reverse=True)
    chosen, seen_cn = [], set()
    for n, en, cn in scored:
        if cn in seen_cn:
            continue
        seen_cn.add(cn)
        chosen.append((n, en, cn))
        if len(chosen) >= top_n:
            break
    parts = [(cn, en) for en, cn in PART_MAP if en in joined][:4]
    std_sym = "; ".join(f"{cn} {en}" for _, en, cn in chosen)
    std_part = "; ".join(f"{cn} {en}" for cn, en in parts)
    return (", ".join(en for _, en, _ in chosen),
            "; ".join(cn for _, _, cn in chosen), std_sym, std_part)


def load_results() -> list[dict]:
    best: dict[str, dict] = {}
    files = glob.glob(str(GAP / "fetch_results_part*.jsonl"))
    for extra in ("fetch_results.jsonl", "fetch_results_retry.jsonl"):
        p = GAP / extra
        if p.exists():
            files.append(str(p))
    for f in files:
        for line in Path(f).read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            key = r.get("key") or r.get("query") or str(len(best))
            if key not in best or r.get("status") == "completed":
                best[key] = r
    return list(best.values())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-mentions", type=int, default=5)
    args = ap.parse_args()

    matrix = ROOT / "src/tools/coverage_audit" / "out" / "coverage_matrix.tsv"
    gap_sym, family, valid = set(), {}, set()
    with matrix.open(encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            nm = row.get("ictv_name") or ""
            if nm:
                valid.add(nm)
            if row.get("gap_symptom") == "1":
                gap_sym.add(nm)
            family[nm] = row.get("family", "")
    print(f"species with a symptom gap: {len(gap_sym)}")

    rows = [r for r in load_results()
            if r.get("status") == "completed" and r.get("body_path")
            and r.get("source") != "metadata_only"]

    per_species: dict[str, dict] = {}
    stats = collections.Counter()
    for r in rows:
        body = Path(r["body_path"])
        name = r.get("ictv_name") or ""
        if not body.exists() or not name:
            continue
        text, meta = EX.load_body(body)
        low = text.lower()
        target = name.lower()
        mentions = low.count(target) if len(target) >= 8 else 0
        ext = EX.extract(body, name, None)
        sym = ext.get("symptom_sentences") or []
        if not sym:
            continue

        named = [s["sentence"] for s in sym
                 if s.get("virus_named")
                 and linked_sentence(scrub_virus(s["sentence"], name))]
        rule = ""
        picked: list[str] = []
        if named:
            picked = named
            rule = "A_sentence_names_virus"
            stats["A"] += 1
        elif mentions >= args.min_mentions:
            # rule B is weaker, so it also demands the causal link
            picked = [s["sentence"] for s in sym
                      if linked_sentence(scrub_virus(s["sentence"], name))]
            rule = "B_single_virus_paper"
            stats["B"] += 1
        if not picked:
            continue
        kept = [s for s in picked
                if not any(b in s.lower() for b in BAD_CONTEXT)]
        if not kept:
            stats["dropped_mixed_context"] += 1
            continue
        picked = kept

        entry = per_species.setdefault(name, {
            "virus": name, "ictv": name, "family": family.get(name, ""),
            "sentences": [], "doi": [], "rule": rule,
            "source_title": meta.get("title", "")[:160],
        })
        entry["sentences"].extend(picked)
        doi = meta.get("doi") or r.get("query", "")
        if doi and doi not in entry["doi"]:
            entry["doi"].append(doi)
        if rule == "A_sentence_names_virus":
            entry["rule"] = rule
        # keep the sentence with the most symptom terms as the quotable evidence
        best = max(picked, key=lambda s: len(TERM_RE.findall(s)))
        if len(TERM_RE.findall(best)) > len(TERM_RE.findall(entry.get("best", ""))):
            entry["best"] = best

    out = []
    for name, e in per_species.items():
        if name not in valid:
            # family-level names and stray labels are not species
            stats["dropped_not_a_species"] += 1
            continue
        en, cn, std_sym, std_part = norm_symptoms(
            [scrub_virus(s, name) for s in e["sentences"]])
        if not std_sym:
            continue
        out.append({
            "source": "literature_gapfill",
            "entry": "",
            "virus": e["virus"],
            "ictv": e["ictv"],
            "family": e["family"],
            "symptoms": cn,
            "symptoms_std": std_sym,
            "parts_std": std_part,
            "n_sentences": len(e["sentences"]),
            "quote": (e.get("best") or e["sentences"][0])[:400],
            "doi": "; ".join(e["doi"][:3]),
            "source_title": e["source_title"],
            "confidence": "high" if e["rule"].startswith("A") else "medium",
            "rule": e["rule"],
            "in_gap": e["virus"] in gap_sym,
            "needs_review": not e["rule"].startswith("A"),
        })

    out.sort(key=lambda x: (not x["in_gap"], -x["n_sentences"]))
    gap_out = [x for x in out if x["in_gap"]]
    print(f"\npapers mined                : {stats['A']} by rule A, {stats['B']} by rule B")
    print(f"species with usable symptoms: {len(out)}")
    print(f"  of them in the symptom gap: {len(gap_out)}")
    print(f"  high confidence           : {sum(1 for x in out if x['confidence'] == 'high')}")
    print(f"  average sentences/species : {sum(x['n_sentences'] for x in out) / max(len(out), 1):.1f}")

    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    with TSV.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        cols = ["virus", "ictv", "family", "symptoms", "symptoms_std", "n_sentences",
                "confidence", "rule", "in_gap", "doi", "source_title"]
        w.writerow(cols)
        for x in out:
            w.writerow([x.get(c, "") for c in cols])
    print(f"\nwrote {OUT.name} and {TSV.name}")

    print("\nsamples from the gap set:")
    for x in gap_out[:8]:
        print(f"  {x['virus'][:38]:38s} [{x['confidence']:6s}] {x['symptoms'][:44]}")
        print(f"      {x['quote'][:110]}")


if __name__ == "__main__":
    main()
