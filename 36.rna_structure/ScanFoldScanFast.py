#!/usr/bin/env python3
# ScanFold 2.0 fast-screen: MFE-only first pass + persistent window pool.
# z-score / MFE / structure are identical to ScanFoldScan.py; ED/centroid are
# optional (two-pass: only windows with z < threshold get pf()).
import argparse, os, time
import numpy as np
import pandas as pd
from Bio import SeqIO
import RNA
from concurrent.futures import ProcessPoolExecutor
from ScanFoldFunctions import get_gc_content, get_cg_ratio, get_au_ratio, get_di_freqs

def _fold(task):
    frag, temp, need_ed = task
    md = RNA.md(); md.temperature = temp
    fc = RNA.fold_compound(frag, md)
    if need_ed:
        fc.pf()
        centroid, _ = fc.centroid()
        ed = round(fc.mean_bp_distance(), 2)
        structure, mfe = fc.mfe()
    else:
        structure, mfe = fc.mfe()
        centroid, ed = "NA", "NA"
    return structure, round(mfe, 2), ed, centroid

def windows(seq, w, s):
    # (reported_start, frag_start, frag_end, reported_end)
    # Reproduce ScanFold 2.0's final-window behaviour exactly, including its
    # 1-based/0-based off-by-one: reported start = len-w+1, fragment = seq[len-w+1:].
    out = []
    i = 0
    while i == 0 or i <= (len(seq) - w):
        out.append((i + 1, i, i + w, i + w))
        i += s
    if s > 1:
        out.append((len(seq) - w + 1, len(seq) - w + 1, len(seq), len(seq)))
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("filename")
    ap.add_argument("-t", type=int, default=37)
    ap.add_argument("-s", type=int, default=1)
    ap.add_argument("-w", type=int, default=120)
    ap.add_argument("-r", type=int, default=100)
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--ed-all", action="store_true", help="compute pf/ED/centroid for every window (full original output)")
    ap.add_argument("--ed", action="store_true", help="two-pass: compute pf/ED only for z < threshold")
    ap.add_argument("--ed-threshold", type=float, default=-2.0)
    ap.add_argument("--outdir", default=".")
    args = ap.parse_args()

    base = os.path.dirname(os.path.abspath(__file__))
    import tensorflow as tf
    mfe_model = tf.keras.models.load_model(os.path.join(base, "MeanMFE"))
    std_model = tf.keras.models.load_model(os.path.join(base, "StdDev"))

    t0 = time.time()
    for rec in SeqIO.parse(args.filename, "fasta"):
        name = rec.name
        seq = str(rec.seq.transcribe())
        wins = windows(seq, args.w, args.s)
        frags = [seq[a:b] for _, a, b, _ in wins]
        # ScanFold 2.0 reports Length=window_size for every window, including
        # the shortened final window; and folds the final window with default
        # RNA.md() (37 C), ignoring -t. Reproduce both for identical z-scores.
        lengths = [args.w] * len(frags)
        temps = [args.t] * len(frags)
        if args.s > 1:
            temps[-1] = 37
        gc = [get_gc_content(f) for f in frags]
        cg = [get_cg_ratio(f) for f in frags]
        au = [get_au_ratio(f) for f in frags]
        di = [get_di_freqs(f) for f in frags]

        with ProcessPoolExecutor(max_workers=args.workers) as ex:
            need_ed = bool(args.ed_all)
            folded = list(ex.map(_fold, [(frags[i], temps[i], need_ed) for i in range(len(frags))], chunksize=4))

        structure = [x[0] for x in folded]
        mfe = [x[1] for x in folded]
        ed = [x[2] for x in folded]
        centroid = [x[3] for x in folded]

        X = pd.DataFrame({
            "Length": lengths, "GCpercent": gc, "CGratio": cg, "AUratio": au
        })
        di_df = pd.DataFrame(di, columns=["AA","AU","AG","AC","UA","UU","UG","UC",
                                          "GA","GU","GG","GC","CA","CU","CG","CC"])
        X = X.join(di_df)
        mean = mfe_model.predict(X, verbose=0)
        std = std_model.predict(X, verbose=0)
        z = [round(float((mfe[i] - mean[i][0]) / std[i][0]), 2) for i in range(len(mfe))]

        if args.ed and not args.ed_all:
            idx = [i for i, v in enumerate(z) if v < args.ed_threshold]
            if idx:
                with ProcessPoolExecutor(max_workers=args.workers) as ex:
                    redone = list(ex.map(_fold, [(frags[i], temps[i], True) for i in idx], chunksize=2))
                for k, i in enumerate(idx):
                    structure[i], mfe[i], ed[i], centroid[i] = redone[k]

        df = pd.DataFrame({
            "Start": [x[0] for x in wins],
            "End": [x[3] for x in wins],
            "Temperature": [args.t] * len(wins),
            "NativeMFE": mfe,
            "Z-score": z,
            "p-value": [0] * len(wins),
            "ED": ed,
            "Sequence": frags,
            "Structure": structure,
            "centroid": centroid,
        })
        out = os.path.join(args.outdir, f"{name}.win_{args.w}.stp_{args.s}.tsv")
        df.to_csv(out, sep="\t", index=False)
        print(f"{name}: {len(wins)} windows -> {out} ({time.time()-t0:.2f}s)")
    print(f"done {time.time()-t0:.2f}s")

if __name__ == "__main__":
    main()
