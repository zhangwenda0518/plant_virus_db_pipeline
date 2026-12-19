#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Precompute per-virus variation from complete GenBank sequences.

For each virus with at least two complete sequences of the same segment:
  - take up to --max-seqs sequences (longest first)
  - align them to the first sequence (Bio.Align.PairwiseAligner)
  - compute A/T/G/C frequencies and polymorphism rate at every reference site
  - write data/site/virus_variation/<slug>.json with all variable sites

The static /viruspage/ reads that file directly; no Explorer interaction.
Viruses with <2 complete sequences are skipped (page shows "insufficient data").

Outputs:
  data/site/virus_variation/<slug>.json
  data/site/virus_variation/meta.json

Usage:
  python src/knowledge/virus_profiles/build_variation.py --limit 200
  python src/knowledge/virus_profiles/build_variation.py --only "Cucumovirus CMV,TYLCV"
  python src/knowledge/virus_profiles/build_variation.py --all
  python src/knowledge/virus_profiles/build_variation.py --limit 200 --refresh
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
DATA = ROOT / "data" / "site"
INDEX = DATA / "virus_pages" / "index.json"
ALIASES = DATA / "virus_pages" / "aliases.json"
SEQ_DIR = DATA / "virus_omics"
OUT = DATA / "virus_variation"
FULL_FASTA = DATA / "Plant_Virus_Full.fasta"
REF_FASTA = DATA / "Plant_Virus_Ref.fasta"
NUC = ("A", "T", "G", "C")


def log(msg):
    print(msg, flush=True)


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def norm(s):
    import unicodedata
    import re
    s = unicodedata.normalize("NFKC", str(s or "")).casefold()
    s = re.sub(r"\s+", " ", s).strip()
    return s


def resolve_map():
    m = {}
    for ent in load_json(INDEX)["entities"]:
        for key in (ent.get("n"), ent.get("i")):
            if key:
                m[norm(key)] = ent["s"]
    for alias, slug in (load_json(ALIASES).get("aliases") or {}).items():
        m.setdefault(norm(alias), slug)
    return m


def align_to_reference(sequences, reference):
    from Bio.Align import PairwiseAligner
    aligner = PairwiseAligner()
    aligner.mode = "global"
    aligner.match_score = 2
    aligner.mismatch_score = -1
    aligner.open_gap_score = -3
    aligner.extend_gap_score = -1
    out = []
    for seq in sequences:
        if not seq:
            out.append("-" * len(reference))
            continue
        try:
            aln = aligner.align(reference, seq)[0]
            ref_a, qry_a = aln[0], aln[1]
            mapped = []
            qi = 0
            for rc in ref_a:
                qc = qry_a[qi]
                if rc == "-":
                    qi += 1
                    continue
                mapped.append(qc)
                qi += 1
            s = "".join(mapped)
            if len(s) < len(reference):
                s = s.ljust(len(reference), "-")
            elif len(s) > len(reference):
                s = s[:len(reference)]
            out.append(s)
        except Exception:
            out.append(seq[:len(reference)].ljust(len(reference), "-"))
    return out


def choose_sequences(rows, max_seqs):
    complete = []
    for r in rows:
        comp = (r.get("completeness") or "").lower()
        if "complete" not in comp and "full" not in comp:
            continue
        if not r.get("accession") or not r.get("length"):
            continue
        complete.append(r)
    if len(complete) < 2:
        return None, []
    by_seg = {}
    for r in complete:
        by_seg.setdefault(r.get("segment") or "1", []).append(r)
    seg, candidates = max(by_seg.items(), key=lambda kv: len(kv[1]))
    candidates.sort(key=lambda r: (-(r.get("length") or 0), r.get("accession") or ""))
    return seg, candidates[:max_seqs]


def compute_variation(slug, rows, seq_index, max_seqs):
    seg, chosen = choose_sequences(rows, max_seqs)
    if not chosen:
        return None
    seqs = []
    used = []
    for r in chosen:
        acc = r["accession"]
        rec = seq_index.get(acc)
        if rec is None and "." in acc:
            rec = seq_index.get(acc.split(".")[0])
        if rec is None:
            continue
        seq = str(rec.seq).upper()
        if len(seq) < 20:
            continue
        seqs.append(seq)
        used.append(acc)
    if len(seqs) < 2:
        return None
    ref = seqs[0]
    aligned = align_to_reference(seqs, ref)
    L = len(ref)
    sites = []
    rates = []
    for pos in range(L):
        chars = [s[pos].upper() for s in aligned]
        counts = {n: chars.count(n) for n in NUC}
        total = sum(counts.values())
        if total < 2:
            continue
        freqs = {n: counts[n] / total for n in NUC}
        rate = 1.0 - max(freqs.values())
        rates.append(rate)
        if rate > 0.001:
            sites.append({
                "p": pos + 1,
                "r": ref[pos].upper() if ref[pos].upper() in NUC else "-",
                "a": round(freqs["A"], 4),
                "t": round(freqs["T"], 4),
                "g": round(freqs["G"], 4),
                "c": round(freqs["C"], 4),
                "rate": round(rate, 4),
            })
    hotspots = sorted(sites, key=lambda x: -x["rate"])[:50]
    return {
        "schema": "pvdb-virus-variation/1",
        "slug": slug,
        "segment": seg,
        "reference": used[0],
        "reference_sequence": ref,
        "length": L,
        "n_sequences": len(seqs),
        "accessions": used,
        "n_variable": len(sites),
        "mean_rate": round(sum(rates) / len(rates), 5) if rates else 0,
        "hotspots": hotspots,
        "sites": sites,
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--limit", type=int, default=200)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--max-seqs", type=int, default=30)
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--fasta", default=str(FULL_FASTA if FULL_FASTA.exists() else REF_FASTA))
    args = ap.parse_args(argv)

    if not SEQ_DIR.exists():
        log("missing %s — run build_omics.py first" % SEQ_DIR)
        return 2
    slug_map = {}
    for p in SEQ_DIR.glob("*.sequences.json"):
        slug_map[p.name[:-len(".sequences.json")]] = p
    if not slug_map:
        log("no sequence bundles in %s" % SEQ_DIR)
        return 2
    wanted = [x.strip() for x in args.only.split(",") if x.strip()]
    rmap = resolve_map()
    if wanted:
        slugs = []
        for w in wanted:
            s = rmap.get(norm(w)) or w
            if s in slug_map:
                slugs.append(s)
        if not slugs:
            log("no matching sequence bundles")
            return 2
    else:
        ranked = []
        for slug, path in slug_map.items():
            try:
                d = load_json(path)
                ranked.append((d.get("total", 0), slug, path))
            except Exception:
                continue
        ranked.sort(reverse=True)
        slugs = [s for _, s, _ in ranked]
        if not args.all:
            slugs = slugs[: max(0, args.limit)]
    if args.dry_run:
        log("selected %d viruses" % len(slugs))
        for s in slugs[:50]:
            log("  " + s)
        return 0
    log("variation: %d viruses, fasta=%s" % (len(slugs), args.fasta))
    from Bio import SeqIO
    t0 = time.time()
    log("indexing FASTA …")
    seq_index = SeqIO.index(args.fasta, "fasta")
    log("indexed %d sequences" % len(seq_index))
    OUT.mkdir(parents=True, exist_ok=True)
    ok = skipped = failed = 0
    errors = []
    for i, slug in enumerate(slugs, start=1):
        out_path = OUT / (slug + ".json")
        if out_path.exists() and not args.refresh:
            skipped += 1
            continue
        try:
            doc = load_json(slug_map[slug])
            var = compute_variation(slug, doc.get("rows") or [], seq_index, args.max_seqs)
            if not var:
                skipped += 1
                log("[%d/%d] SKIP %-48s insufficient complete sequences" % (i, len(slugs), slug))
                continue
            with open(out_path, "w", encoding="utf-8") as fh:
                json.dump(var, fh, ensure_ascii=False, separators=(",", ":"))
            ok += 1
            log("[%d/%d] OK   %-48s %d seqs, %d sites, %.1fs" % (
                i, len(slugs), slug, var["n_sequences"], var["n_variable"], time.time() - t0))
        except Exception as exc:
            failed += 1
            errors.append((slug, str(exc)[:200]))
            log("[%d/%d] FAIL %-48s %s" % (i, len(slugs), slug, exc))
    seq_index.close()
    meta = {
        "schema": "pvdb-virus-variation-meta/1",
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "selected": len(slugs),
        "ok": ok,
        "skipped": skipped,
        "failed": failed,
        "elapsed_sec": round(time.time() - t0, 1),
        "fasta": args.fasta,
        "max_seqs": args.max_seqs,
        "errors": errors[-30:],
    }
    with open(OUT / "meta.json", "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=2)
    log("done %s" % json.dumps(meta, ensure_ascii=False))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
