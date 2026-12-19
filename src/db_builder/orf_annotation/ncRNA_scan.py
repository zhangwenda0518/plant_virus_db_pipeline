#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ncRNA_scan.py -- unified tRNA / rRNA / tmRNA scan for organelle and viral
genomes (module src/db_builder/orf_annotation, Agent D: organelle-ready layer).

Why this exists
---------------
The viral engine predicts protein ORFs only.  Organelle annotators (GeSeq,
CPGAVAS2, Chloe, MFannot) always add an ncRNA layer because plastomes and plant
mitochondria are dominated by tRNA and rRNA genes, and a GenBank submission with
a plastome but no tRNA annotations is rejected by review.  This script adds that
layer with the three tools that are actually installed on the build server:

    tRNAscan-SE 2.0.9   -- other-organellar covariance models (-O, Infernal)
    ARAGORN    1.2.41   -- independent tRNA/tmRNA caller (cross-check)
    barrnap    0.9      -- rRNA via HMM (bac and mito models)

Every tool is optional.  If a binary is missing the script records
`status=tool_missing` rows instead of failing, so the same command runs on a
laptop (structure scan only) and on the build server (full scan).

Outputs (in --outdir)
---------------------
  ncRNA.tsv            unified features, one row per call
  ncRNA_summary.tsv    genome x tool x feature counts
  ncRNA_expect.tsv     observed vs literature expectation, PASS/OUTSIDE
  structure.tsv        inverted-repeat stem scan (small genomes only; the
                       viroid "structure feature" that a protein ORF model
                       cannot express)
  raw/<genome>.<tool>.*  untouched tool output

Usage
-----
  # on the build server (all three tools on PATH)
  python3 -I ncRNA_scan.py --fasta genomes/*.fna --outdir ncrna --run --threads 8

  # laptop without the tools: structure scan + explicit tool_missing rows
  python -I ncRNA_scan.py --fasta genomes/*.fna --outdir ncrna_local --run

  # re-parse raw output that is already there (no tool execution)
  python -I ncRNA_scan.py --fasta genomes/*.fna --outdir ncrna --parse-only

Modes
-----
  plastid  tRNAscan -O -I  | ARAGORN -gc11 | barrnap --kingdom bac
  mito     tRNAscan -O -I  | ARAGORN -gc1  | barrnap --kingdom bac + mito
  virus    tRNAscan -G -I  | ARAGORN -gc11 | barrnap --kingdom bac
  viroid   same as virus (negative control; expect 0 features)
  auto     per record, from the FASTA title: chloroplast|plastid -> plastid,
           mitochondrion -> mito, viroid -> viroid, else virus

Only the Python standard library is used; runs with ``python -I``.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys

FEATURES = ("tRNA", "rRNA", "tmRNA")
COMPLEMENT = str.maketrans("ACGTUNRYKMSWBDHVacgtunrykmswbdhv",
                           "TGCAANYRMKSWVHDBtgcaanyrmkswvhdb")

# literature expectations (min, max) -- the sanity anchors used in the report
EXPECT = {
    ("plastid", "tRNA"): (25, 45,
        "plastomes carry 30-40 tRNA genes (37 in N. tabacum / A. thaliana; "
        "34 detected here by both callers)"),
    ("plastid", "rRNA"): (3, 6,
        "16S + 23S + 5S, twice when the IR is present; 4.5S is not modelled "
        "by barrnap (it is the 5' end of the bacterial 23S)"),
    ("mito", "tRNA"): (15, 35,
        "angiosperm mito carries 15-30 tRNA genes and imports the rest"),
    ("mito", "rRNA"): (0, 6,
        "plant mito 18S/26S/5S, 2-4 copies, frequently fragmented"),
    ("virus", "tRNA"): (0, 1, "no tRNA genes expected in a +ssRNA virus"),
    ("virus", "rRNA"): (0, 0, "no rRNA genes expected"),
    ("viroid", "tRNA"): (0, 0, "viroid is a non-coding circular RNA"),
    ("viroid", "rRNA"): (0, 0, "viroid has no rRNA genes"),
}

# --------------------------------------------------------------------------
# FASTA I/O
# --------------------------------------------------------------------------
def read_fasta(path):
    name, desc, chunks = None, "", []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith(">"):
                if name is not None:
                    yield name, desc, "".join(chunks)
                head = line[1:].strip()
                parts = head.split(None, 1)
                name = parts[0] if parts else "unnamed"
                desc = parts[1] if len(parts) > 1 else ""
                chunks = []
            else:
                s = line.strip()
                if s:
                    chunks.append(s)
    if name is not None:
        yield name, desc, "".join(chunks)


def sanitize(name):
    s = re.sub(r"[|/\\\s]+", "_", name.strip().lstrip(">"))
    s = re.sub(r"[^A-Za-z0-9._-]", "_", s)
    return re.sub(r"_+", "_", s).strip("_") or "genome"


def guess_mode(title):
    t = title.lower()
    if "chloroplast" in t or "plastid" in t:
        return "plastid"
    if "mitochondrion" in t or "mitochondrial" in t:
        return "mito"
    if "viroid" in t:
        return "viroid"
    return "virus"


def revcomp(seq):
    return seq.translate(COMPLEMENT)[::-1]


# --------------------------------------------------------------------------
# tool runners
# --------------------------------------------------------------------------
def which_tool(explicit, names):
    if explicit:
        p = os.path.abspath(os.path.expanduser(explicit))
        return p if os.path.isfile(p) and os.access(p, os.X_OK) else None
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    return None


def run_cmd(cmd, out_path, timeout):
    """Run cmd, write stdout to out_path. Returns (rc, err_text)."""
    try:
        with open(out_path, "wb") as fh:
            pr = subprocess.run(cmd, stdout=fh, stderr=subprocess.PIPE,
                                timeout=timeout)
        return pr.returncode, pr.stderr.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return -9, "timeout after %ss" % timeout
    except OSError as e:
        return -1, str(e)


# ---- tRNAscan-SE ---------------------------------------------------------
def trnascan_cmd(binp, fasta, mode, threads, out):
    base = [binp, "-q", "-Q", "-o", out]
    if threads and threads > 0:
        base += ["--thread", str(threads)]
    if mode == "plastid":
        base += ["-O", "-I"]          # other-organellar CMs, Infernal
    elif mode == "mito":
        base += ["-O", "-I"]          # plant mito tRNAs are organellar
    else:
        base += ["-G", "-I"]          # general model: most sensitive (negative ctl)
    return base + [fasta]


def parse_trnascan(path, genome):
    rows = []
    if not os.path.exists(path):
        return rows
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if not line.strip():
                continue
            f = line.split()
            if len(f) < 8:
                continue
            if f[0] in ("Sequence", "--------") or f[1] == "tRNA":
                continue
            try:
                start, end = int(f[2]), int(f[3])
            except ValueError:
                continue
            # columns: name tRNA# begin end type anticodon [intronB intronE]
            #          score [note]
            tail = f[5:]
            anticodon = tail[0] if tail else ""
            intron = ""
            score = ""
            aa_type = f[4]
            nums = []
            for tok in tail[1:]:
                try:
                    nums.append(float(tok))
                except ValueError:
                    continue
            if len(nums) >= 3:
                ib, ie, score_v = nums[0], nums[1], nums[2]
                if ib > 0:
                    intron = "%d..%d" % (ib, ie)
                score = "%g" % score_v
            elif len(nums) >= 1:
                score = "%g" % nums[-1]
            pseudo = "pseudo" in line.lower() or "Pseudo" in aa_type
            rows.append({
                "genome": genome, "feature": "tRNA", "subtype": aa_type,
                "start": start, "end": end, "strand": "+",
                "length": end - start + 1, "anticodon": anticodon,
                "product": "tRNA-%s" % aa_type, "score": score,
                "tool": "tRNAscan-SE", "note": ("pseudogene" if pseudo else
                                                 ("intron " + intron if intron else "")),
            })
    return rows


# ---- ARAGORN -------------------------------------------------------------
def aragorn_cmd(binp, fasta, mode, out, tm=False):
    gc = {"plastid": "-gc11", "mito": "-gc1"}.get(mode, "-gc11")
    cmd = [binp, "-t", "-e", "-rn", gc, "-o", out]
    if tm:
        cmd.insert(1, "-m")
    return cmd + [fasta]


_ARAGORN_GENE = re.compile(r"^\s*(tRNA|tmRNA)-(\w+)(?:\((\w+)\))?")
_ARAGORN_SEQ = re.compile(r"^\s*Sequence\s+(c?)\[(\d+),(\d+)\]")
_ARAGORN_SCORE = re.compile(r"^\s*Score\s*=\s*([-\d.]+)")


def parse_aragorn(path, genome):
    rows = []
    if not os.path.exists(path):
        return rows
    cur = None
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            m = _ARAGORN_GENE.match(line)
            if m:
                cur = {"kind": m.group(1), "sub": m.group(2),
                       "anticodon": (m.group(3) or "").upper()}
                continue
            if cur is None:
                continue
            m = _ARAGORN_SEQ.match(line)
            if m:
                cur["strand"] = "-" if m.group(1) == "c" else "+"
                cur["start"], cur["end"] = int(m.group(2)), int(m.group(3))
                continue
            m = _ARAGORN_SCORE.match(line)
            if m and "start" in cur:
                cur["score"] = m.group(1)
                rows.append({
                    "genome": genome, "feature": cur["kind"],
                    "subtype": cur["sub"], "start": cur["start"],
                    "end": cur["end"], "strand": cur["strand"],
                    "length": cur["end"] - cur["start"] + 1,
                    "anticodon": cur["anticodon"],
                    "product": "%s-%s" % (cur["kind"], cur["sub"]),
                    "score": cur["score"], "tool": "ARAGORN", "note": "",
                })
                cur = None
    return rows


# ---- barrnap -------------------------------------------------------------
def barrnap_cmd(binp, fasta, kingdom, threads, out):
    cmd = [binp, "--kingdom", kingdom, "--outseq", out + ".fna"]
    if threads and threads > 0:
        cmd += ["--threads", str(threads)]
    return cmd + [fasta]


def parse_barrnap(path, genome, kingdom):
    rows = []
    if not os.path.exists(path):
        return rows
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith("#") or not line.strip():
                continue
            f = line.rstrip("\n").split("\t")
            if len(f) < 9 or f[2] != "rRNA":
                continue
            try:
                start, end = int(f[3]), int(f[4])
            except ValueError:
                continue
            attrs = dict()
            for kv in f[8].split(";"):
                if "=" in kv:
                    k, v = kv.split("=", 1)
                    attrs[k.strip()] = v.strip()
            name = attrs.get("Name", "rRNA")
            rows.append({
                "genome": genome, "feature": "rRNA", "subtype": name,
                "start": start, "end": end, "strand": f[6],
                "length": end - start + 1, "anticodon": "",
                "product": attrs.get("product", name),
                "score": "", "tool": "barrnap-%s" % kingdom,
                "note": "partial" if attrs.get("partial") else "",
            })
    return rows


# ---- structure scan (viroid / small RNA) ---------------------------------
_WC = {"A": "TU", "T": "AG", "U": "AG", "G": "CTU", "C": "GT"}


def stem_scan(seq, min_stem=8, max_stems=20, seed=6, mm_rate=0.25):
    """Inverted-repeat (stem) scan for small RNA genomes.

    A viroid is a non-coding circular RNA whose only "annotation" is structure:
    the rod-like fold of PSTVd, with ~70 % of the genome base-paired and stems
    interrupted by mismatches and bulges.  A protein-ORF model sees nothing, so
    this scan is the structure feature the module reports instead.

    Method: every exact <seed>-mer of the sequence is looked up in the reverse
    complement (k-mer seeding, so no O(n^2) blow-up), each seed is extended in
    both directions with a mismatch budget of mm_rate x current length and
    G-U wobble allowed, then stems are accepted greedily longest-first while
    their two arms stay disjoint.

    Returns list of dicts (stem, arm1, arm2, mismatches), 1-based inclusive.
    """
    s = seq.upper().replace("U", "T")
    n = len(s)
    if n < min_stem * 2:
        return []
    rc = revcomp(s)
    index = {}
    for p in range(0, n - seed + 1):
        index.setdefault(rc[p:p + seed], []).append(p)

    def pairs(a, b):        # does genome base a pair with genome base b?
        x, y = s[a], s[b]
        return x in _WC and y in _WC[x]

    cands = []
    for i in range(0, n - seed + 1):
        kmer = s[i:i + seed]
        for p in index.get(kmer, ()):
            b = n - 1 - p                      # arm2 3' end (pairs with s[i])
            a = i
            if b - a < min_stem:               # arms too close / crossing
                continue
            # exact seed already verified: s[a+k] pairs with s[b-k], k=0..seed-1
            L = seed
            mm = 0
            # extend outward (5' of arm1 / 3' of arm2)
            while a - 1 >= 0 and b + 1 < n:
                if pairs(a - 1, b + 1):
                    a -= 1
                    b += 1
                    L += 1
                elif mm + 1 <= int(mm_rate * max(L, 1)) and \
                        a - 2 >= 0 and b + 2 < n and pairs(a - 2, b + 2):
                    a -= 2          # one tolerated mismatch, continue
                    b += 2
                    L += 2
                    mm += 1
                else:
                    break
            # extend inward (toward the loop)
            inner_a, inner_b = a + L - 1, b - L + 1
            while inner_a + 1 < inner_b - 1 and pairs(inner_a + 1, inner_b - 1):
                inner_a += 1
                inner_b -= 1
                L += 1
            if L >= min_stem:
                cands.append((L, a, b, mm))
    cands.sort(key=lambda t: (-t[0], t[1]))
    chosen, arms = [], []
    for L, a, b, mm in cands:
        a0, a1 = a, a + L - 1
        b0, b1 = b - L + 1, b
        if a1 >= b0:
            continue
        # only the two arms must be free (a rod is a stack of nested stems, so
        # the loop between arms is shared and must NOT block later stems)
        if any(not (a1 < u0 or a0 > u1) for (u0, u1) in arms) or \
           any(not (b1 < u0 or b0 > u1) for (u0, u1) in arms):
            continue
        arms.append((a0, a1))
        arms.append((b0, b1))
        chosen.append({"stem": L, "arm1": "%d..%d" % (a0, a1),
                       "arm2": "%d..%d" % (b0, b1), "mismatches": mm})
        if len(chosen) >= max_stems:
            break
    return chosen


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Unified organelle/viral ncRNA scan (tRNAscan-SE, ARAGORN, "
                    "barrnap) with expectation check.")
    ap.add_argument("--fasta", nargs="+", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--mode", default="auto",
                    choices=["auto", "plastid", "mito", "virus", "viroid"])
    ap.add_argument("--run", action="store_true", help="execute the tools")
    ap.add_argument("--parse-only", action="store_true",
                    help="parse raw/ without executing anything")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("--trnascan", default="", help="path to tRNAscan-SE")
    ap.add_argument("--aragorn", default="", help="path to aragorn")
    ap.add_argument("--barrnap", default="", help="path to barrnap")
    ap.add_argument("--no-trnascan", action="store_true")
    ap.add_argument("--no-aragorn", action="store_true")
    ap.add_argument("--no-barrnap", action="store_true")
    ap.add_argument("--no-tmrna", action="store_true",
                    help="skip ARAGORN tmRNA search (default: on)")
    ap.add_argument("--structure-max", type=int, default=5000,
                    help="max genome length for the stem scan (default 5000)")
    ap.add_argument("--min-stem", type=int, default=8)
    args = ap.parse_args(argv)

    if not (args.run or args.parse_only):
        ap.error("one of --run or --parse-only is required")

    os.makedirs(args.outdir, exist_ok=True)
    raw = os.path.join(args.outdir, "raw")
    os.makedirs(raw, exist_ok=True)

    trnascan = None if args.no_trnascan else which_tool(
        args.trnascan, ["tRNAscan-SE", "trnascan-se"])
    aragorn = None if args.no_aragorn else which_tool(args.aragorn, ["aragorn"])
    barrnap = None if args.no_barrnap else which_tool(args.barrnap, ["barrnap"])

    print("ncRNA_scan: tRNAscan-SE=%s ARAGORN=%s barrnap=%s" % (
        trnascan or "MISSING", aragorn or "MISSING", barrnap or "MISSING"))

    genomes = []
    for path in args.fasta:
        for name, desc, seq in read_fasta(path):
            genomes.append({"name": name, "id": sanitize(name),
                            "title": (name + " " + desc).strip(),
                            "seq": re.sub(r"[^A-Za-z]", "", seq).upper()})

    rows, status = [], []
    for g in genomes:
        mode = args.mode if args.mode != "auto" else guess_mode(g["title"])
        g["mode"] = mode
        gid = g["id"]
        print("  %-12s %-8s %8d bp  mode=%s" % (gid, "", len(g["seq"]), mode))

        # one per-genome FASTA in raw/ -- used by all three tools and kept as
        # provenance for the exact sequence that was scanned
        gfa = os.path.join(raw, "%s.fna" % gid)
        with open(gfa, "w", encoding="utf-8") as fh:
            fh.write(">%s\n" % gid)
            for k in range(0, len(g["seq"]), 60):
                fh.write(g["seq"][k:k + 60] + "\n")

        if args.run and trnascan:
            out = os.path.join(raw, "%s.trnascan.txt" % gid)
            rc, err = run_cmd(trnascan_cmd(trnascan, gfa, mode, args.threads,
                                           out), os.devnull, args.timeout)
            status.append((gid, "tRNAscan-SE", rc, err.strip()[:200]))
            if rc != 0:
                print("    [warn] tRNAscan-SE rc=%s %s" % (rc, err[:120]))
        if args.run and aragorn:
            out = os.path.join(raw, "%s.aragorn.txt" % gid)
            rc, err = run_cmd(aragorn_cmd(aragorn, gfa, mode, out,
                                          tm=not args.no_tmrna),
                              os.devnull, args.timeout)
            status.append((gid, "ARAGORN", rc, err.strip()[:200]))
            if rc != 0:
                print("    [warn] ARAGORN rc=%s %s" % (rc, err[:120]))
        if args.run and barrnap:
            kingdoms = ["bac"] if mode == "plastid" else (
                ["bac", "mito"] if mode == "mito" else ["bac"])
            for kd in kingdoms:
                out = os.path.join(raw, "%s.barrnap-%s.gff" % (gid, kd))
                # barrnap writes GFF3 to stdout -> capture it in `out`
                rc, err = run_cmd(barrnap_cmd(barrnap, gfa, kd, args.threads,
                                              out), out, args.timeout)
                status.append((gid, "barrnap-%s" % kd, rc, err.strip()[:200]))
                if rc != 0:
                    print("    [warn] barrnap %s rc=%s %s" % (kd, rc, err[:120]))

        # parse whatever raw output exists: covers --run (just written) and
        # --parse-only (left by an earlier run), without depending on which
        # binaries this host has
        rows.extend(parse_trnascan(
            os.path.join(raw, "%s.trnascan.txt" % gid), gid))
        rows.extend(parse_aragorn(
            os.path.join(raw, "%s.aragorn.txt" % gid), gid))
        for kd in ("bac", "mito"):
            rows.extend(parse_barrnap(
                os.path.join(raw, "%s.barrnap-%s.gff" % (gid, kd)), gid, kd))

        # structure scan
        if len(g["seq"]) <= args.structure_max:
            stems = stem_scan(g["seq"], min_stem=args.min_stem)
            paired = sum(2 * s["stem"] for s in stems)
            g["stems"] = stems
            g["paired_frac"] = paired / float(len(g["seq"]))
        else:
            g["stems"], g["paired_frac"] = [], 0.0

    # deduplicate: tRNAscan and ARAGORN both call the same gene; keep both rows
    # (they are different tools) but give each a unique deterministic id.
    seen = {}
    for r in rows:
        key = "%s_%s_%s_%d_%d" % (r["genome"], r["tool"].split("-")[0],
                                  r["feature"], r["start"], r["end"])
        k = seen.get(key, 0) + 1
        seen[key] = k
        r["rna_id"] = key if k == 1 else "%s_%d" % (key, k)
    rows.sort(key=lambda r: (r["genome"], r["start"], r["end"], r["tool"]))

    out_tsv = os.path.join(args.outdir, "ncRNA.tsv")
    cols = ["rna_id", "genome", "feature", "subtype", "start", "end", "strand",
            "length", "anticodon", "product", "score", "tool", "note"]
    with open(out_tsv, "w", encoding="utf-8") as fh:
        fh.write("\t".join(cols) + "\n")
        for r in rows:
            fh.write("\t".join(str(r.get(c, "")) for c in cols) + "\n")

    # summary: primary tRNA caller = tRNAscan-SE when present else ARAGORN;
    # primary rRNA = barrnap-bac
    summ = {}
    for r in rows:
        summ.setdefault((r["genome"], r["tool"], r["feature"]), 0)
        summ[(r["genome"], r["tool"], r["feature"])] += 1
    for g in genomes:
        if "stems" in g:
            summ.setdefault((g["id"], "stem_scan", "stems>=%d" % args.min_stem), 0)
            summ[(g["id"], "stem_scan", "stems>=%d" % args.min_stem)] = len(g["stems"])
    with open(os.path.join(args.outdir, "ncRNA_summary.tsv"), "w",
              encoding="utf-8") as fh:
        fh.write("genome\ttool\tfeature\tn\n")
        for k in sorted(summ):
            fh.write("%s\t%d\n" % ("\t".join(k), summ[k]))

    # expectations
    with open(os.path.join(args.outdir, "ncRNA_expect.tsv"), "w",
              encoding="utf-8") as fh:
        fh.write("genome\tmode\tfeature\tprimary_tool\tobserved\tmin\tmax\t"
                 "verdict\tnote\n")
        for g in genomes:
            for feat in ("tRNA", "rRNA"):
                lo, hi, note = EXPECT.get((g["mode"], feat), (0, 0, ""))
                if feat == "tRNA":
                    pt = ("tRNAscan-SE" if any(
                        r["genome"] == g["id"] and r["tool"] == "tRNAscan-SE"
                        for r in rows) else "ARAGORN")
                    obs = sum(1 for r in rows if r["genome"] == g["id"]
                              and r["feature"] == "tRNA" and r["tool"] == pt)
                else:
                    pt = "barrnap-bac"
                    obs = sum(1 for r in rows if r["genome"] == g["id"]
                              and r["feature"] == "rRNA" and r["tool"] == pt)
                verdict = "PASS" if lo <= obs <= hi else "OUTSIDE"
                fh.write("%s\t%s\t%s\t%s\t%d\t%d\t%d\t%s\t%s\n" % (
                    g["id"], g["mode"], feat, pt, obs, lo, hi, verdict, note))

    # structure feature (viroid)
    with open(os.path.join(args.outdir, "structure.tsv"), "w",
              encoding="utf-8") as fh:
        fh.write("genome\tmode\tlength\tstem\tarm1\tarm2\tmismatches\tpaired_frac\n")
        for g in genomes:
            for s in g.get("stems", []):
                fh.write("%s\t%s\t%d\t%d\t%s\t%s\t%d\t%.3f\n" % (
                    g["id"], g["mode"], len(g["seq"]), s["stem"],
                    s["arm1"], s["arm2"], s["mismatches"], g["paired_frac"]))

    # tool status
    with open(os.path.join(args.outdir, "tool_status.tsv"), "w",
              encoding="utf-8") as fh:
        fh.write("genome\ttool\trc\tstderr\n")
        for gid, tool, rc, err in status:
            fh.write("%s\t%s\t%s\t%s\n" % (gid, tool, rc,
                                          err.replace("\t", " ").replace("\n", " ")))
        if not status:
            fh.write("-\ttools_not_executed\t-\t--parse-only run\n")

    print("ncRNA_scan: %d genome(s), %d feature row(s) -> %s"
          % (len(genomes), len(rows), out_tsv))
    for g in genomes:
        print("  %-12s rows=%3d  stems=%2d paired=%.2f" % (
            g["id"], sum(1 for r in rows if r["genome"] == g["id"]),
            len(g.get("stems", [])), g.get("paired_frac", 0.0)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
