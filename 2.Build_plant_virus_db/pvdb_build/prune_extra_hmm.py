#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""prune_extra_hmm.py -- probe-prune VirBot / RdRpCatch / RVDB-prot into pvdb extra layers

Same policy as pfam/vog/vfam v1.2: use the pvdb reference protein set as probes,
keep only models with an included domain i-E<=IE_KEEP on probes, and record the
per-source E-value calibration table (REF_Z = full library model count).
"""
from __future__ import annotations

import csv
import io
import json
import os
import subprocess
import sys
import tempfile

NAME = "pvdb"
VERSION = os.environ.get("PVDB_VERSION", "v1.0")
IE_KEEP = float(os.environ.get("PVDB_PRUNE_IE", "1e-2"))
LAYERS = ("virbot", "rdrpcatch", "rvdbp")
USAGE_HINT = ("python3 prune_extra_hmm.py --db <db> --layer virbot --src VirBot.hmm "
              "[--taxa taxa.tsv] [--ie 1e-2] [--threads 16]")


# ---------------------------------------------------------------- HMM text records
def iter_hmm_records(path):
    """Split a HMMER3 text library into records: yield (name, [lines]) in file order."""
    name = None
    buf = []
    with io.open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith("HMMER3/"):
                if name is not None:
                    yield name, buf
                name = None
                buf = [line]
            elif line.rstrip("\n") == "//":
                if name is not None:
                    buf.append(line)
                    yield name, buf
                name = None
                buf = []
            else:
                if name is None and line.startswith("NAME "):
                    name = line[5:].strip()
                buf.append(line)
    if name is not None:
        yield name, buf


def extract_records(src, keep, out_path):
    """Copy records whose NAME is in keep-set, in source order. Atomic write."""
    kept, written = 0, 0
    tmp = out_path + ".tmp"
    with io.open(tmp, "w", encoding="utf-8", newline="\n") as out:
        for name, rec in iter_hmm_records(src):
            if name in keep:
                out.write("".join(rec))
                kept += 1
                written += sum(len(x) for x in rec)
    os.replace(tmp, out_path)
    return kept


# ---------------------------------------------------------------- probing
def probe_pyhmmer(src, refset, threads=16, ie=IE_KEEP, min_cov=0.0):
    """pyhmmer hmmsearch: full library vs probe set -> {model: (n_proteins, best_ie)}"""
    import pyhmmer
    alph = pyhmmer.easel.Alphabet.amino()
    with pyhmmer.plan7.HMMFile(src) as hf:
        hmms = list(hf)
    full = len(hmms)
    with pyhmmer.easel.SequenceFile(refset, digital=True, alphabet=alph) as sf:
        seqs = sf.read_block()
    stats = {}
    import sys as _sys
    for i, hits in enumerate(pyhmmer.hmmer.hmmsearch(
            hmms, seqs, cpus=threads, Z=len(seqs)), 1):
        hmm = hits.query
        name = hmm.name.decode() if isinstance(hmm.name, bytes) else hmm.name
        acc = ""
        _a = getattr(hmm, "accession", None)
        if _a:
            acc = _a.decode() if isinstance(_a, bytes) else str(_a)
        prots, best = set(), None
        for hit in hits:
            for dom in hit.domains:
                if not dom.included:
                    continue
                ie_v = float(dom.i_evalue)
                if ie_v > ie:
                    continue
                if min_cov > 0:
                    mlen = float(getattr(getattr(dom, "hmm", None), "M", 0) or 0)
                    if mlen > 0 and (dom.env_to - dom.env_from + 1) / mlen < min_cov:
                        continue
                prots.add(hit.name.decode() if isinstance(hit.name, bytes) else hit.name)
                if best is None or ie_v < best:
                    best = ie_v
        if prots:
            stats[name] = (len(prots), best, acc)
        if i % 1000 == 0:
            _sys.stderr.write("  probed %d/%d models\n" % (i, full))
    return full, stats


def probe_hmmsearch(src, refset, threads=16, ie=IE_KEEP, min_cov=0.0, workdir=None):
    """hmmer binary fallback: hmmsearch --domtblout -> {model: (n_proteins, best_ie, acc)}"""
    exe = os.environ.get("HMMSEARCH", "hmmsearch")
    domtbl = os.path.join(workdir, "probe.domtbl")
    with io.open(domtbl, "w", encoding="utf-8", newline="\n") as fh:
        subprocess.run([exe, "--cpu", str(threads), "-Z", "1", "--domtblout", fh.name,
                        src, refset], check=True, capture_output=True, text=True)
    stats = {}
    with io.open(domtbl, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith("#"):
                continue
            f = line.split()
            if len(f) < 19:
                continue
            model, _tlen, prot = f[0], f[1], f[2]
            ie_v = float(f[10])
            if ie_v > ie:
                continue
            if min_cov > 0:
                env_len = int(f[18]) - int(f[17]) + 1
                if int(f[1]) > 0 and env_len / float(f[1]) < min_cov:
                    continue
            e = stats.get(model)
            if e is None:
                stats[model] = [set([prot]), ie_v, ""]
            else:
                e[0].add(prot)
                if ie_v < e[1]:
                    e[1] = ie_v
    return None, stats


# ---------------------------------------------------------------- side tables
def load_table(path):
    """Read a tab table, guess model-id column and taxon column -> {model: taxon}"""
    out = {}
    if not os.path.isfile(path):
        raise SystemExit("taxa/info table not found: %s" % path)
    with io.open(path, encoding="utf-8", errors="replace") as fh:
        rd = csv.reader(fh, delimiter="	")
        header = next(rd, None)
        low = [c.strip().lower().lstrip("#") for c in header] if header else []
        name_i = next((i for i, c in enumerate(low)
                       if c in ("model", "name", "target", "hmm", "id")), 0)
        val_i = next((i for i, c in enumerate(low)
                      if c in ("taxon", "taxon_name", "tax", "lca", "lineage", "taxonomy")), 1)
        for row in rd:
            if len(row) > max(name_i, val_i):
                k = row[name_i].strip()
                v = row[val_i].strip()
                if k and v:
                    out[k] = v
    return out


# ---------------------------------------------------------------- outputs
def atomic_write_text(text, path):
    tmp = path + ".tmp"
    with io.open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    os.replace(tmp, path)


def merge_refz(meta_dir, prefix, layer, full, kept):
    """Merge this layer's row into meta/<prefix>.hmm_refz.tsv (atomic rewrite)."""
    path = os.path.join(meta_dir, prefix + ".hmm_refz.tsv")
    rows, order = {}, []
    if os.path.isfile(path):
        with io.open(path, encoding="utf-8", errors="replace") as fh:
            for r in csv.DictReader(fh, delimiter="\t"):
                k = (r.get("layer") or "").strip()
                if k:
                    rows[k] = r
                    order.append(k)
    if layer not in rows:
        order.append(layer)
    rows[layer] = {"layer": layer, "full_models": str(full or 0),
                   "kept_models": str(kept)}
    cols = ["layer", "full_models", "kept_models"]
    lines = ["\t".join(cols)]
    for k in order:
        lines.append("\t".join(rows[k].get(c, "") for c in cols))
    atomic_write_text("\n".join(lines) + "\n", path)
    return path


def write_support(meta_dir, prefix, layer, stats):
    """meta/<prefix>.<layer>_support.tsv: model, acc, n_proteins, best_ie."""
    path = os.path.join(meta_dir, prefix + "." + layer + "_support.tsv")
    lines = ["model\tacc\tn_proteins\tbest_ie"]
    for m, (n, ie, acc) in sorted(stats.items(), key=lambda x: x[1][0], reverse=True):
        lines.append("%s\t%s\t%d\t%.3g" % (m, acc, n, ie))
    atomic_write_text("\n".join(lines) + "\n", path)
    return path


def normalize_virbot_keys(table):
    """VirBot released tables are 1-based index keyed (1,2,3...); its HMM model
    names are cluster_<N>. When every key is a pure digit, rewrite keys to
    cluster_<N> so name-keyed joins work."""
    if table and all(k.isdigit() for k in table):
        return {("cluster_%s" % k): v for k, v in table.items()}
    return table


def write_taxa_subset(meta_dir, prefix, layer, table, kept):
    """meta/<prefix>.<layer>_taxa.tsv (model, taxon), restricted to kept models."""
    path = os.path.join(meta_dir, prefix + "." + layer + "_taxa.tsv")
    lines = ["model\ttaxon"]
    n_hit = 0
    for m in kept:
        t = table.get(m)
        if t:
            lines.append("%s\t%s" % (m, t))
            n_hit += 1
    atomic_write_text("\n".join(lines) + "\n", path)
    return path, n_hit


# ---------------------------------------------------------------- main
def run_one(layer, src, db, args):
    """Prune one source library into the pvdb extra layer."""
    meta_dir = os.path.join(db, "meta")
    hmm_dir = os.path.join(db, "hmm")
    for d in (meta_dir, hmm_dir):
        os.makedirs(d, exist_ok=True)
    prefix = "%s-%s" % (NAME, VERSION)
    refset = os.path.join(db, "seq", prefix + ".prot.faa")
    if not os.path.isfile(refset):
        raise SystemExit("probe refset not found: %s" % refset)
    work = tempfile.mkdtemp(prefix="pvdb_prune_")
    if args.backend == "pyhmmer":
        full, stats = probe_pyhmmer(src, refset, args.threads, args.ie, args.min_cov)
    else:
        full, stats = probe_hmmsearch(src, refset, args.threads, args.ie,
                                      args.min_cov, work)
    if full is None:
        full = count_models(src)
    kept = {m for m in stats}
    out_hmm = os.path.join(hmm_dir, prefix + "." + layer + ".hmm")
    n_out = extract_records(src, kept, out_hmm)
    supp = write_support(meta_dir, prefix, layer, stats)
    refz_path = merge_refz(meta_dir, prefix, layer, full, len(kept))
    taxa_path, taxa_matched = "", 0
    if args.taxa:
        table = normalize_virbot_keys(load_table(args.taxa))
        taxa_path, taxa_matched = write_taxa_subset(meta_dir, prefix, layer, table, kept)
    elif args.info:
        table = load_table(args.info)
        taxa_path, taxa_matched = write_taxa_subset(meta_dir, prefix, layer, table, kept)
    report = {
        "layer": layer, "src": src, "ie": args.ie, "min_cov": args.min_cov,
        "full_models": full, "kept_models": len(kept),
        "support_tsv": supp, "refz_tsv": refz_path,
        "taxa_tsv": taxa_path, "taxa_matched": taxa_matched,
        "out_hmm": out_hmm, "records_written": n_out,
    }
    if args.report:
        atomic_write_text(json.dumps(report, ensure_ascii=False, indent=2), args.report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report


def count_models(src):
    """Count HMMER3 records (full model count = this source REF_Z)."""
    return sum(1 for _n, _r in iter_hmm_records(src))


def main():
    import argparse
    ap = argparse.ArgumentParser(description=USAGE_HINT)
    ap.add_argument("--db", required=True, help="pvdb dir with seq/meta/hmm")
    ap.add_argument("--layer", required=True, choices=list(LAYERS))
    ap.add_argument("--src", required=True, help="full .hmm library")
    ap.add_argument("--taxa", default="", help="VirBot taxa table (model -> taxon)")
    ap.add_argument("--info", default="", help="RVDB .info.tab (model -> LCA taxon)")
    ap.add_argument("--ie", type=float, default=IE_KEEP)
    ap.add_argument("--min-cov", type=float, default=0.0)
    ap.add_argument("--backend", choices=("pyhmmer", "hmmsearch"), default="pyhmmer")
    ap.add_argument("--threads", type=int, default=16)
    ap.add_argument("--report", default="")
    args = ap.parse_args()
    run_one(args.layer, args.src, args.db, args)


if __name__ == "__main__":
    main()
