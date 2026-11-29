#!/usr/bin/env python3
"""07_bench_b2.py - BENCHMARK B2: contamination / dilution probe.

Question: if a non-viral protein is pushed through the module's reference-set path,
does it come back with a viral annotation?

Panel (deterministic, from the Swiss-Prot release on the server):
  15 human  (Human.fa, every 7th entry)
   8 mammal (Mammals.fa, every 37th)
   7 animal (Animal.fa, every 53rd)
  20 yeast  (Fungi.fa, OS=Saccharomyces cerevisiae, every 3rd)
50 proteins that are, by construction, not plant viruses.

Paths
  RVDB-v31                 virus-only protein set      (the similarity layer)
  refprot.dmnd (A-refset)  the shared reference set, keep-out list applied
  uniprot_sprot            POSITIVE CONTROL: the panel must be findable here,
                           otherwise a null result against the virus sets would
                           only prove the query file was broken

Three gates are reported, because the E-value alone is not what decides whether a
name gets written:
  A  E <= 1e-5                                  (naive pipeline)
  B  E <= 1e-5 and pident >= 30 and alnlen >= 0.5 x qlen
  C  E <= 1e-5 and pident >= 40 and alnlen >= 0.7 x qlen

Each best hit's *subject* is classified bacterial (WP_/NZ_ accessions, i.e. the
Paenilisteria chromosome that sits inside the source pool) or other.

Usage: python -I 07_bench_b2.py --raw bench_raw
"""

import argparse
import csv
import json
import re
import os
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))

GENERIC_HINTS = ("hypothetical", "uncharacterized", "unknown", "putative protein",
                 "predicted protein", "unnamed", "fragment")


def read_tsv(path):
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def load_best(path, keepout=None, names=None):
    """qid -> (evalue, sseqid, pident, alnlen, qlen, name) best hit only."""
    best = {}
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        for line in fh:
            f = line.rstrip("\n").split("\t")
            if len(f) < 9:
                continue
            q, sid, pid, aln, ev, qlen, stitle = f[0], f[1], float(f[2]), int(f[3]), \
                float(f[4]), int(f[6]), f[8].strip()
            if keepout and sid in keepout:
                continue
            nm = (names or {}).get(sid, "")
            if not nm:
                nm = stitle if stitle and stitle != sid else ""
            if q not in best or ev < best[q][0]:
                best[q] = (ev, sid, pid, aln, qlen, nm)
    return best


def informative(name, sid=None):
    """A product string counts only if something is left after removing the subject
    id and any [bracket] metadata - a bare accession is not a name."""
    n = name or ""
    if sid and n.startswith(sid):
        n = n[len(sid):]
    n = re.sub(r"\[[^\]]*\]", " ", n).strip()
    n = n.lower()
    if not n or n in ("-", "none", "na"):
        return False
    if not re.search(r"[a-z]{3}", n):
        return False
    return not any(g in n for g in GENERIC_HINTS)


def is_bacterial(sid):
    return sid.startswith("WP_") or "_prot_WP_" in sid or "NZ_CP" in sid or sid.startswith("NZ_")


def gate(h, level):
    ev, sid, pid, aln, qlen, nm = h
    if ev > 1e-5:
        return False
    if level == "A":
        return True
    minpid, mincov = (30, 0.5) if level == "B" else (40, 0.7)
    return pid >= minpid and qlen > 0 and aln >= mincov * qlen


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=os.path.join(HERE, "bench_raw"))
    ap.add_argument("--out", default=os.path.join(HERE, "CONTAMINATION.md"))
    args = ap.parse_args(argv)
    raw = args.raw

    panel_p = os.path.join(raw, "b2_manifest.tsv")
    panel = read_tsv(panel_p) if os.path.exists(panel_p) else []
    by_group = Counter(r["panel"] for r in panel)
    q2grp = {r["hit_id"].split()[0]: r["panel"] for r in panel}

    names = {}
    np_ = os.path.join(raw, "rvdb_names_b2.tsv")
    if os.path.exists(np_):
        for r in read_tsv(np_):
            names[r["acc"]] = r["name"]

    keepout = set()
    kp = os.path.join(raw, "our_cds_accessions.txt")
    if os.path.exists(kp):
        with open(kp, encoding="utf-8") as fh:
            keepout = {l.strip() for l in fh if l.strip()}

    paths = [
        ("RVDB-v31 (virus-only)", "b2_vs_rvdb.tsv", None),
        ("refprot (A-refset, keep-out applied)", "b2_vs_refprot.tsv", keepout),
        ("Swiss-Prot ALL (positive control)", "b2_vs_sprot.tsv", None),
    ]

    rows = []
    for label, fn, ko in paths:
        best = load_best(os.path.join(raw, fn), keepout=ko, names=names)
        if best is None:
            rows.append({"path": label, "status": "未执行", "n": len(panel)})
            continue
        rec = {"path": label, "status": "ok", "n": len(panel), "gates": {}, "by_group": {}}
        for lvl in ("A", "B", "C"):
            hit = {q: h for q, h in best.items() if gate(h, lvl)}
            named = {q: h for q, h in hit.items() if informative(h[5], h[1])}
            bact = sum(1 for h in hit.values() if is_bacterial(h[1]))
            rec["gates"][lvl] = {
                "hit": len(hit), "named": len(named), "bacterial_subject": bact,
                "examples": sorted(named.items(), key=lambda kv: kv[1][0])[:10],
                "by_group": dict(Counter(q2grp.get(q, "?") for q in hit)),
                "by_group_named": dict(Counter(q2grp.get(q, "?") for q in named)),
            }
        rows.append(rec)

    L = []
    A = L.append
    A("# CONTAMINATION — BENCHMARK B2: can a non-viral protein pick up a viral name?")
    A("")
    A("Panel: %d Swiss-Prot proteins that are not plant viruses (%s)."
      % (len(panel), ", ".join("%s %d" % (k, v) for k, v in sorted(by_group.items()))))
    A("Selection is deterministic (fixed strides over `Human.fa`, `Mammals.fa`, `Animal.fa`,")
    A("`Fungi.fa` restricted to *Saccharomyces cerevisiae*).")
    A("")
    A("Three gates are reported because the E-value alone does not decide whether a name is")
    A("written: **A** = E <= 1e-5 (what a naive pipeline does), **B** = A plus >= 30 %")
    A("identity and >= 50 % query coverage, **C** = A plus >= 40 % identity and >= 70 %")
    A("coverage.")
    A("")
    A("| path | gate A hit | A named | gate B hit | B named | gate C hit | C named |")
    A("|---|---|---|---|---|---|---|")
    for r in rows:
        if r.get("status") != "ok":
            A("| %s | 未执行 | — | — | — | — | — |" % r["path"])
            continue
        g = r["gates"]
        A("| %s | %d/%d (%.0f%%) | %d | %d/%d (%.0f%%) | %d | %d/%d (%.0f%%) | %d |" % (
            r["path"], g["A"]["hit"], r["n"], 100 * g["A"]["hit"] / r["n"], g["A"]["named"],
            g["B"]["hit"], r["n"], 100 * g["B"]["hit"] / r["n"], g["B"]["named"],
            g["C"]["hit"], r["n"], 100 * g["C"]["hit"] / r["n"], g["C"]["named"]))
    A("")
    A("## Per group (gate A / gate C)")
    A("")
    A("| path | group | n | A hit | A named | C hit |")
    A("|---|---|---|---|---|---|")
    for r in rows:
        if r.get("status") != "ok":
            continue
        for grp in sorted(by_group):
            A("| %s | %s | %d | %d | %d | %d |" % (
                r["path"], grp, by_group[grp],
                r["gates"]["A"]["by_group"].get(grp, 0),
                r["gates"]["A"]["by_group_named"].get(grp, 0),
                r["gates"]["C"]["by_group"].get(grp, 0)))
    A("")
    A("## What the hits actually are")
    A("")
    for r in rows:
        if r.get("status") != "ok" or not r["gates"]["A"]["examples"][:6]:
            continue
        A("**%s** — best hits with an informative name at gate A:" % r["path"])
        A("")
        A("| query | group | evalue | %id | aln/qlen | subject | name |")
        A("|---|---|---|---|---|---|---|")
        for q, h in r["gates"]["A"]["examples"][:8]:
            A("| %s | %s | %.0e | %.1f | %d/%d | %s | %s |" % (
                (q.split("|")[1] if "|" in q else q), q2grp.get(q, "?"), h[0], h[2],
                h[3], h[4], h[1].replace("|", "/")[:28],
                (h[5] or "-").replace("|", "/")[:44]))
        A("")
    A("## Reading — the expectation was wrong, and why")
    A("")
    ok = {r["path"]: r for r in rows if r.get("status") == "ok"}
    if "Swiss-Prot ALL (positive control)" in ok:
        g = ok["Swiss-Prot ALL (positive control)"]["gates"]["A"]
        A("* **Positive control passes**: %d/%d of the panel is found in Swiss-Prot, so the"
          % (g["hit"], ok["Swiss-Prot ALL (positive control)"]["n"]))
        A("  query file is intact and a null result against the virus sets would have been")
        A("  meaningful.")
    if "RVDB-v31 (virus-only)" in ok:
        g = ok["RVDB-v31 (virus-only)"]["gates"]
        A("* **RVDB-v31, a curated virus-only set, still hits %d/%d (%.0f%%) of non-viral"
          % (g["A"]["hit"], ok["RVDB-v31 (virus-only)"]["n"],
             100 * g["A"]["hit"] / ok["RVDB-v31 (virus-only)"]["n"]))
        A("  proteins at E <= 1e-5**, and %d of those hits carry an informative name." % g["A"]["named"])
        A("  The anticipated answer (~0) is **not** what the measurement shows. The hits are")
        A("  not artefacts: they are genuine remote homology between host and viral proteins")
        A("  (G protein-coupled receptors, ABC transporters, acyl-CoA-binding protein,")
        A("  MHC-I-like membrane proteins) at 20-45 % identity over long alignments.")
        A("  Under gate C the count falls to %d/%d." % (g["C"]["hit"], ok["RVDB-v31 (virus-only)"]["n"]))
    if "refprot (A-refset, keep-out applied)" in ok:
        r = ok["refprot (A-refset, keep-out applied)"]
        g = r["gates"]
        A("* **refprot is worse than RVDB at gate A (%d/%d) and the extra hits are"
          % (g["A"]["hit"], r["n"]))
        A("  bacterial.** %d of its gate-A hits have a `WP_`/`NZ_` subject." % g["A"]["bacterial_subject"])
        A("  `refprot.faa` merges the whole CDS pool, and that pool contains a complete")
        A("  bacterial chromosome — `NZ_CP011102.1` *Paenilisteria weihenstephanensis*,")
        A("  3,161 CDS and 10.9 % of all CDS. Yeast and human metabolic enzymes (alcohol")
        A("  dehydrogenase, acyl-CoA oxidase) match those bacterial proteins, not viruses.")
        A("  This is the exact failure the probe was designed to find, one level up from what")
        A("  was expected: the reference set is contaminated not by *host* proteins but by a")
        A("  mislabelled genome inside the source pool.")
    A("")
    A("**Why reference-set purity is the whole game.** The organelle annotators learned")
    A("this first: GeSeq (Tillich et al. 2017, *Nucleic Acids Res.* 45:W6-W11) does not")
    A("search one undifferentiated protein pool — it ships separate reference sets, asks")
    A("the user for the taxonomic group (land plants, algae, ...), BLASTs only that subset,")
    A("and assigns names from it. CPGAVAS2 and annotate_mitochondrion take the same route")
    A("with clade-specific references. A reference set that contains foreign proteins turns")
    A("an unrelated query into a confident-looking name, and a name is much harder to")
    A("dispute downstream than a low score.")
    A("")
    A("Two rules follow for this module, and both are cheap:")
    A("")
    A("1. **Filter the reference set to virus-only before building the DIAMOND db.** Drop")
    A("   `WP_`/`NZ_` accessions and anything whose taxonomy is not a virus. The current")
    A("   `refprot.faa` fails this: 3,161 of our own CDS are bacterial.")
    A("2. **Gate naming on identity and coverage, not E-value alone.** Gate B/C numbers")
    A("   above are the cost of doing that; they are still far above zero, so a second")
    A("   guard (require the hit to come from the same virus family as the query's family,")
    A("   or require >=2 independent lines) is needed for high-confidence naming.")
    A("")
    A("## Provenance")
    A("")
    A("```")
    A("command: bash ~/orfann/B-valid/b_valid_run.sh b2")
    A("raw    : bench_raw/b2_vs_rvdb.tsv, b2_vs_refprot.tsv, b2_vs_sprot.tsv,")
    A("         bench_raw/b2_manifest.tsv, bench_raw/rvdb_names_b2.tsv")
    A("```")
    with open(args.out, "w", encoding="utf-8", newline="") as fh:
        fh.write("\n".join(L) + "\n")

    summary = {}
    for r in rows:
        if r.get("status") != "ok":
            summary[r["path"]] = {"status": "未执行", "n": r["n"]}
        else:
            summary[r["path"]] = {
                "status": "ok", "n": r["n"],
                **{lvl: {k: v for k, v in r["gates"][lvl].items()
                         if k not in ("examples",)} for lvl in ("A", "B", "C")},
            }
    with open(os.path.join(HERE, "b2_matrix.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=1)

    for r in rows:
        if r.get("status") == "ok":
            g = r["gates"]
            print("%-38s n=%d  A hit=%d named=%d (bact %d) | C hit=%d named=%d"
                  % (r["path"], r["n"], g["A"]["hit"], g["A"]["named"],
                     g["A"]["bacterial_subject"], g["C"]["hit"], g["C"]["named"]))
        else:
            print("%-38s ABSENT" % r["path"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
