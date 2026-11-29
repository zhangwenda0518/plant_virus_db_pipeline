#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""h1_panels.py -- build every held-out panel the benchmark needs (local step).

Writes into ``validation/holdout/panels/``:

 Experiment 1  leave-one-genus-out
   genus_<G>.faa        <=200 proteins of genus G (seeded sample, qid = G__NNNN)
   genus_<G>.meta.tsv   qid, key, accession, protein_id, species, genus, family,
                        gold_function, gold_verbatim, gold_class, gold_locus, aa_len
   exp1_manifest.json   the 8 genera, their CDS/species counts and sample sizes

 Experiment 2  whole-genome hold-out
   exp2_candidates.tsv  accession, family, species, n_cds, aa_len_median, ...
   exp2_shortlist.faa   proteins of the shortlisted genomes (qid = E2__<acc>__NN)
   exp2_shortlist.meta.tsv
   exp2_genomes.fna     the shortlisted genome sequences
   exp2_gold.tsv        gold CDS of the shortlisted genomes (from pv_cds_meta)

 Experiment 3  novel-protein reality check
   exp3_pool.faa        cross63 (qid X__*) + pLDDT<50 (qid P__*)
   exp3_pool.meta.tsv

All sampling is deterministic (seed 20261101).  Runs with ``python -I``; stdlib
only.  Nothing here talks to the server.
"""

import argparse
import collections
import json
import os
import random
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import h0_common as H

# the 8 genera: one per family, all present in cds_annot.tsv (verified counts)
GENUS_PLAN = [
    ("Potyvirus", "Potyviridae"),
    ("Begomovirus", "Geminiviridae"),
    ("Orthotospovirus", "Tospoviridae"),
    ("Carlavirus", "Betaflexiviridae"),
    ("Polerovirus", "Solemoviridae"),
    ("Ampelovirus", "Closteroviridae"),
    ("Fijivirus", "Spinareoviridae"),
    ("Badnavirus", "Caulimoviridae"),
]
CAP = 200
NON_PLANT = {"Chlorovirus", "Phycodnaviridae", "NZ_CP011102.1"}


def _ensure_dirs():
    os.makedirs(H.PANELS, exist_ok=True)
    os.makedirs(H.RESULTS, exist_ok=True)


# -------------------------------------------------------------------------
# protein sequences by key
# -------------------------------------------------------------------------
_PID_RX = re.compile(r"\[protein_id=([^\]]+)\]")


def load_proteins(faa_path):
    """key -> sequence, plus protein_id -> key (first record wins)."""
    by_key = {}
    by_pid = {}
    for name, desc, seq in H.read_faa(faa_path):
        pid = ""
        m = _PID_RX.search(desc)
        if m:
            pid = m.group(1)
        acc = ""
        if name.startswith("lcl|"):
            body = name[4:]
            if "_prot_" in body:
                acc = body.split("_prot_", 1)[0]
                if not pid:
                    tail = body.split("_prot_", 1)[1]
                    pid = re.sub(r"_\d+$", "", tail)
        key = "%s|%s" % (acc, pid) if acc and pid else name
        if pid and pid not in by_pid:
            by_pid[pid] = key
        if key not in by_key:
            by_key[key] = seq
    return by_key, by_pid


# -------------------------------------------------------------------------
# Experiment 1
# -------------------------------------------------------------------------
def build_exp1(prot_by_key, prot_by_pid, seed):
    rows_by_genus = collections.defaultdict(list)
    cds_count = collections.Counter()
    species_by_genus = collections.defaultdict(set)
    for row in H.iter_tsv(H.CDS_ANNOT):
        g = (row.get("genus") or "").strip()
        if not g:
            continue
        cds_count[g] += 1
        species_by_genus[g].add((row.get("species") or "").strip())
        rows_by_genus[g].append(row)

    manifest = {"seed": seed, "cap": CAP, "genera": []}
    pooled = []
    for genus, family in GENUS_PLAN:
        rows = rows_by_genus.get(genus, [])
        if not rows:
            raise SystemExit("genus %s absent from cds_annot.tsv" % genus)
        # keep only rows whose protein sequence we can actually retrieve
        usable = []
        for r in rows:
            key = r["key"]
            pid = (r.get("protein_id") or "").strip()
            seq = prot_by_key.get(key)
            if not seq and pid:
                k2 = prot_by_pid.get(pid)
                seq = prot_by_key.get(k2) if k2 else None
                if seq:
                    key = k2
            if seq:
                usable.append((key, r, seq))
        usable.sort(key=lambda t: t[0])
        rng = random.Random("%s|%d" % (genus, seed))
        picked = usable if len(usable) <= CAP else rng.sample(usable, CAP)
        picked.sort(key=lambda t: t[0])

        faa, meta = [], []
        for i, (key, r, seq) in enumerate(picked, 1):
            qid = "%s__%04d" % (genus, i)
            gold = (r.get("canonical_function") or "").strip()
            verb = (r.get("verbatim_function") or "").strip()
            gcls = H.sem_class(gold or verb)
            faa.append((qid, "gold_class=%s" % gcls, seq))
            meta.append([qid, key, r.get("accession", ""), r.get("protein_id", ""),
                         r.get("species", ""), genus, family, gold, verb, gcls,
                         int(bool(H.looks_like_locus(gold or verb))), len(seq)])
            pooled.append((qid, "genus=%s" % genus, seq))
        H.write_faa(os.path.join(H.PANELS, "genus_%s.faa" % genus), faa)
        H.write_tsv(os.path.join(H.PANELS, "genus_%s.meta.tsv" % genus),
                    ["qid", "key", "accession", "protein_id", "species", "genus",
                     "family", "gold_function", "gold_verbatim", "gold_class",
                     "gold_locus", "aa_len"], meta)
        mix = collections.Counter(m[9] for m in meta)
        manifest["genera"].append({
            "genus": genus, "family": family,
            "cds_in_pool": cds_count[genus],
            "species_in_pool": len(species_by_genus[genus]),
            "usable": len(usable), "sampled": len(picked),
            "species_sampled": len({m[4] for m in meta}),
            "class_mix": dict(sorted(mix.items(), key=lambda kv: -kv[1])),
            "gold_class_informative": sum(1 for m in meta if m[9] != "other"),
            "gold_locus_labels": sum(m[10] for m in meta),
        })
        print("[h1] exp1 %-16s pool=%-5d usable=%-5d sampled=%-4d species=%-4d "
              "class_informative=%d" % (genus, cds_count[genus], len(usable),
                                        len(picked), len({m[4] for m in meta}),
                                        sum(1 for m in meta if m[9] != "other")),
              file=sys.stderr)
    H.write_faa(os.path.join(H.PANELS, "exp1_pool.faa"), pooled)
    H.write_json(os.path.join(H.PANELS, "exp1_manifest.json"), manifest)
    return manifest


# -------------------------------------------------------------------------
# Experiment 2 candidates
# -------------------------------------------------------------------------
def build_exp2(prot_by_key, prot_by_pid, seed, per_family=6):
    info = {}
    for r in H.iter_tsv(H.INFO_TSV):
        info[(r.get("Accession") or "").strip()] = r

    cds = collections.defaultdict(list)
    for r in H.iter_tsv(H.CDS_ANNOT):
        acc = (r.get("accession") or "").strip()
        fam = (r.get("family") or "").strip()
        if acc and fam and fam not in NON_PLANT:
            cds[acc].append(r)

    by_family = collections.defaultdict(list)
    for acc, rows in cds.items():
        if len(rows) < 3:
            continue
        inf = info.get(acc)
        if not inf or (inf.get("Nuc_Completeness") or "").strip() != "complete":
            continue
        # every CDS must have a sequence
        n_seq = 0
        for r in rows:
            key = r["key"]
            if key in prot_by_key:
                n_seq += 1
            elif prot_by_pid.get((r.get("protein_id") or "").strip()) in prot_by_key:
                n_seq += 1
        if n_seq < 3:
            continue
        fam = rows[0]["family"]
        by_family[fam].append((acc, rows, inf))

    fam_rank = sorted(by_family, key=lambda f: (-len(by_family[f]), f))
    chosen_fams = fam_rank[:6]
    print("[h1] exp2 eligible families (top by eligible complete genomes):",
          [(f, len(by_family[f])) for f in fam_rank[:10]], file=sys.stderr)
    print("[h1] exp2 chosen families:", chosen_fams, file=sys.stderr)

    shortlist, cand_rows, gold_rows = [], [], []
    for fam in chosen_fams:
        entries = sorted(by_family[fam], key=lambda t: t[0])
        # deterministic shortlist; the final pick is made after measuring
        # how far each genome is from refprot (h4)
        keep = entries if len(entries) <= per_family else \
            sorted(random.Random("%s|%d" % (fam, seed)).sample(entries, per_family),
                   key=lambda t: t[0])
        for acc, rows, inf in keep:
            shortlist.append((acc, fam, rows))
            cand_rows.append([acc, fam, rows[0].get("species", ""),
                              len(rows),
                              (inf.get("GenBank_Title") or "").strip()[:120]])

    faa, meta = [], []
    for acc, fam, rows in shortlist:
        for i, r in enumerate(sorted(rows, key=lambda x: x["key"]), 1):
            key = r["key"]
            seq = prot_by_key.get(key)
            if not seq:
                key = prot_by_pid.get((r.get("protein_id") or "").strip(), key)
                seq = prot_by_key.get(key)
            if not seq:
                continue
            qid = "E2__%s__%03d" % (acc, i)
            gold = (r.get("canonical_function") or "").strip()
            verb = (r.get("verbatim_function") or "").strip()
            faa.append((qid, "gold_class=%s" % H.sem_class(gold or verb), seq))
            meta.append([qid, acc, key, fam, r.get("protein_id", ""),
                         r.get("species", ""), gold, verb,
                         H.sem_class(gold or verb), len(seq)])
            gold_rows.append([acc, r.get("protein_id", ""), key, fam,
                              r.get("species", ""), gold, verb,
                              H.sem_class(gold or verb),
                              int(bool(H.looks_like_locus(gold or verb)))])
    H.write_faa(os.path.join(H.PANELS, "exp2_shortlist.faa"), faa)
    H.write_tsv(os.path.join(H.PANELS, "exp2_shortlist.meta.tsv"),
                ["qid", "accession", "key", "family", "protein_id", "species",
                 "gold_function", "gold_verbatim", "gold_class", "aa_len"], meta)
    H.write_tsv(os.path.join(H.PANELS, "exp2_candidates.tsv"),
                ["accession", "family", "species", "n_cds", "title"], cand_rows)
    H.write_tsv(os.path.join(H.PANELS, "exp2_gold.tsv"),
                ["accession", "protein_id", "key", "family", "species",
                 "gold_function", "gold_verbatim", "gold_class", "gold_locus"],
                gold_rows)

    # extract the genome sequences (one streaming pass over the 431 MB pool)
    want = {acc for acc, _f, _r in shortlist}
    got = set()

    def recs():
        for name, desc, seq in H.read_faa(H.GENOME_FASTA):
            if name in want:
                got.add(name)
                yield name, "", seq
    H.write_faa(os.path.join(H.PANELS, "exp2_genomes.fna"), recs())
    print("[h1] exp2 shortlist genomes=%d sequences_found=%d families=%d"
          % (len(want), len(got), len(chosen_fams)), file=sys.stderr)
    H.write_json(os.path.join(H.PANELS, "exp2_selection.json"),
                 {"families": chosen_fams,
                  "shortlist": sorted(want),
                  "missing_sequences": sorted(want - got)})
    return chosen_fams


# -------------------------------------------------------------------------
# Experiment 3
# -------------------------------------------------------------------------
def build_exp3(prot_by_key, prot_by_pid):
    recs, meta = [], []
    n_cross = 0
    for name, desc, seq in H.read_faa(H.CROSS63_FAA):
        key = name[2:] if name.startswith("x_") else name
        qid = "X__%04d" % (n_cross + 1)
        n_cross += 1
        cls = H.sem_class("")
        recs.append((qid, "set=cross63", seq))
        meta.append([qid, "cross63", key, "", "", "", "", cls, len(seq)])

    n_p = 0
    plddt = {}
    for r in H.iter_tsv(H.CDS_ANNOT):
        p = (r.get("plddt") or "").strip()
        if not p:
            continue
        try:
            v = float(p)
        except ValueError:
            continue
        if v < 50.0:
            plddt[r["key"]] = (v, r)
    for key in sorted(plddt):
        v, r = plddt[key]
        seq = prot_by_key.get(key)
        if not seq:
            k2 = prot_by_pid.get((r.get("protein_id") or "").strip())
            seq = prot_by_key.get(k2) if k2 else None
        if not seq:
            continue
        n_p += 1
        qid = "P__%04d" % n_p
        gold = (r.get("canonical_function") or "").strip()
        verb = (r.get("verbatim_function") or "").strip()
        cls = H.sem_class(gold or verb)
        recs.append((qid, "set=plddt_lt50", seq))
        meta.append([qid, "plddt_lt50", key, r.get("species", ""),
                     r.get("family", ""), gold, "%.1f" % v, cls, len(seq)])
    H.write_faa(os.path.join(H.PANELS, "exp3_pool.faa"), recs)
    H.write_tsv(os.path.join(H.PANELS, "exp3_pool.meta.tsv"),
                ["qid", "set", "key", "species", "family", "gold_function",
                 "plddt", "gold_class", "aa_len"], meta)
    print("[h1] exp3 cross63=%d plddt_lt50=%d total=%d"
          % (n_cross, n_p, len(recs)), file=sys.stderr)
    return {"cross63": n_cross, "plddt_lt50": n_p}


# -------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description="build hold-out panels (local)")
    ap.add_argument("--seed", type=int, default=H.SEED)
    ap.add_argument("--per-family", type=int, default=6,
                    help="shortlist size per family for experiment 2")
    ap.add_argument("--only", choices=("exp1", "exp2", "exp3"), default=None)
    args = ap.parse_args(argv)
    _ensure_dirs()

    print("[h1] loading protein sequences from %s" % H.PV_FAA, file=sys.stderr)
    prot_by_key, prot_by_pid = load_proteins(H.PV_FAA)
    print("[h1] proteins: %d keys, %d protein_ids"
          % (len(prot_by_key), len(prot_by_pid)), file=sys.stderr)

    if args.only in (None, "exp1"):
        build_exp1(prot_by_key, prot_by_pid, args.seed)
    if args.only in (None, "exp2"):
        build_exp2(prot_by_key, prot_by_pid, args.seed, args.per_family)
    if args.only in (None, "exp3"):
        build_exp3(prot_by_key, prot_by_pid)
    print("[h1] done; panels in %s" % H.PANELS, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
