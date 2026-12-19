# -*- coding: utf-8 -*-
"""Extract plant-virus mentions from mirrored country regulation files.

Inputs
------
data/site/country_files_mirror.json   manifest of mirrored documents
data/site/plant_virus_names.json      canonical plant-virus names
data/site/name_mapping.tsv            aliases / common names

Outputs
-------
data/site/country_virus_mentions.json
    per country: files scanned, viruses mentioned, evidence sentence, source file

Usage:
    python src/knowledge/quarantine_registry/extract_country_virus_mentions.py [--limit N]
"""
from __future__ import annotations

import argparse
import html
import json
import re
import subprocess
import sys
import zipfile
from collections import defaultdict

import ahocorasick
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
MANIFEST = ROOT / "data" / "site" / "country_files_mirror.json"
PLANT = ROOT / "data" / "site" / "plant_virus_names.json"
MAPPING = ROOT / "data" / "site" / "name_mapping.tsv"
OUT = ROOT / "data" / "site" / "country_virus_mentions.json"
MIRROR = Path("D:/acdrun/country_mirror")


def docx_text(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
        xml = re.sub(r"</w:p>", "\n", xml)
        return re.sub(r"<[^>]+>", " ", xml)
    except Exception:
        return ""


def pdf_text(path: Path) -> str:
    try:
        out = subprocess.run(["pdftotext", "-l", "60", "-enc", "UTF-8", str(path), "-"],
                             capture_output=True, timeout=120)
        return out.stdout.decode("utf-8", "replace")
    except Exception:
        return ""


def html_text(path: Path) -> str:
    try:
        s = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""
    s = re.sub(r"<script.*?</script>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<style.*?</style>", " ", s, flags=re.S | re.I)
    return html.unescape(re.sub(r"<[^>]+>", " ", s))


def doc_text(path: Path) -> str:
    """Binary Word 97 (.doc) via antiword; some WTO docs are served as .doc
    even when the requested URL ended in .docx, and land with an .asp suffix."""
    try:
        out = subprocess.run(["antiword", str(path)], capture_output=True, timeout=120)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.decode("utf-8", "replace")
    except Exception:
        pass
    try:
        raw = path.read_bytes().decode("latin-1", "ignore")
        return " ".join(re.findall(r"[ -~]{6,}", raw))
    except Exception:
        return ""


def read_text(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".pdf":
        return pdf_text(path)
    if ext == ".docx":
        return docx_text(path)
    if ext in (".html", ".htm"):
        return html_text(path)
    if ext == ".doc":
        return doc_text(path)
    if ext in (".asp", ".aspx"):
        try:
            if path.read_bytes()[:4] == b"\xd0\xcf\x11\xe0":
                return doc_text(path)
        except Exception:
            pass
        return html_text(path)
    return ""


# PDF tables often extract as a block of "1." "2." … numbers followed by a
# block of names.  Name matching then sees bare numbers and misses the list.
# Pair the two blocks by order so "1. Acleris spp." is contiguous again.
_NUM_ONLY = re.compile(r"^\s*(\d{1,3})\s*[.)]?\s*$")
_NAME_LIKE = re.compile(r"[A-Za-z]{3,}")


def reorder_numbered_blocks(text: str, min_run: int = 3) -> str:
    lines = text.split("\n")
    out: list[str] = []
    i = 0
    n = len(lines)
    while i < n:
        m = _NUM_ONLY.match(lines[i])
        if not m:
            out.append(lines[i])
            i += 1
            continue
        j = i
        nums: list[str] = []
        while j < n:
            if _NUM_ONLY.match(lines[j]):
                nums.append(_NUM_ONLY.match(lines[j]).group(1))
                j += 1
                continue
            if not lines[j].strip():
                # blank line inside a numbered block: keep the run going when
                # the next non-empty line is another number
                k2 = j
                while k2 < n and not lines[k2].strip():
                    k2 += 1
                if k2 < n and _NUM_ONLY.match(lines[k2]):
                    j = k2
                    continue
            break
        while j < n and not lines[j].strip():
            j += 1
        # the next len(nums) non-empty lines must look like names
        names: list[str] = []
        k = j
        while k < n and len(names) < len(nums):
            line = lines[k].strip()
            if line:
                if _NUM_ONLY.match(line):  # another number block: abort
                    break
                names.append(line)
            k += 1
        ok = (
            len(nums) >= min_run
            and len(names) == len(nums)
            and sum(1 for s in names if _NAME_LIKE.search(s)) >= len(nums) * 0.6
            and all(len(s) <= 200 for s in names)
        )
        if ok:
            out.extend(f"{num}. {name}" for num, name in zip(nums, names))
            i = k
        else:
            out.extend(lines[i:j])
            i = j
    return "\n".join(out)



def build_patterns():
    plant = set(json.loads(PLANT.read_text(encoding="utf-8"))["names"])
    alias = {n: n for n in plant}
    if MAPPING.exists():
        for line in MAPPING.read_text(encoding="utf-8", errors="replace").splitlines()[1:]:
            cols = line.split("\t")
            if len(cols) < 2:
                continue
            canon = cols[1].strip()
            if canon not in plant:
                continue
            for a in (cols[0].strip(), cols[2].strip() if len(cols) > 2 else ""):
                if len(a) >= 6 and a.lower() not in ("virus", "viroid"):
                    alias.setdefault(a, canon)
    # drop aliases that are subsets of a longer alias to reduce regex size
    automaton = ahocorasick.Automaton()
    for name, canon in alias.items():
        key = name.lower()
        if len(key) < 6:
            continue
        automaton.add_word(key, (name, canon))
    automaton.make_automaton()
    return automaton, alias


def sentence_around(text: str, start: int, end: int) -> str:
    left = max(text.rfind(".", 0, start), text.rfind("\n", 0, start))
    right_candidates = [i for i in (text.find(".", end), text.find("\n", end)) if i != -1]
    right = min(right_candidates) if right_candidates else min(len(text), end + 200)
    return re.sub(r"\s+", " ", text[left + 1:right + 1]).strip()[:300]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--chars", type=int, default=250000)
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    pat, alias = build_patterns()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    docs = [d for d in manifest["documents"] if d["status"] == "ok"]
    if args.limit:
        docs = docs[: args.limit]
    print("documents:", len(docs), flush=True)

    by_country = defaultdict(lambda: {"files": 0, "viruses": {}})
    scanned = 0
    for d in docs:
        path = MIRROR / d["local_path"]
        if not path.exists():
            continue
        text = reorder_numbered_blocks(read_text(path))[: args.chars]
        scanned += 1
        if not text.strip():
            continue
        rec = by_country[d["country"]]
        rec["files"] += 1
        seen = rec["viruses"]
        low = text.lower()
        for end, (name, canon) in pat.iter(low):
            start = end - len(name) + 1
            prev = low[start - 1] if start > 0 else " "
            nxt = low[end + 1] if end + 1 < len(low) else " "
            if prev.isalpha() or nxt.isalpha():
                continue
            key = canon.lower()
            if key in seen:
                continue
            seen[key] = {
                "virus": canon,
                "matched_text": text[start:end + 1],
                "evidence": sentence_around(text, start, end + 1),
                "source_file": d["local_path"],
                "source_url": d["source_url"],
            }
        if scanned % 25 == 0:
            print("scanned", scanned, "countries", len(by_country), flush=True)

    countries = []
    for c, rec in sorted(by_country.items()):
        viruses = sorted(rec["viruses"].values(), key=lambda x: x["virus"].lower())
        countries.append({"country": c, "files_scanned": rec["files"],
                          "n_viruses": len(viruses), "viruses": viruses})
    payload = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "note": ("Plant-virus names found in the mirrored national regulation files. "
                 "Matching is name-based against the local plant-virus alias index; "
                 "mentions are evidence snippets, not validated regulated status."),
        "documents_scanned": scanned,
        "n_countries": len(countries),
        "n_country_virus_pairs": sum(c["n_viruses"] for c in countries),
        "countries": countries,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("scanned docs:", scanned, "countries:", len(countries),
          "pairs:", payload["n_country_virus_pairs"], flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
