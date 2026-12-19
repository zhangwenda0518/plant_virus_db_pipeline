# -*- coding: utf-8 -*-
"""BPfold contact-probability maps for every window.

Writes, per window:
  maps/<safe_key>.npz          cm_ds (128x128 float16, block-mean), n_pairs_at_0.8, n_pairs_raw
  maps_index.jsonl             {key, win, len, n_pairs, cm_mean, cm_p90, cm_max, ds_path}
Resumes from maps_done.txt (plus keys already present in maps_index.jsonl).
"""
import argparse, glob, hashlib, io, json, os, re, time
import numpy as np
import torch

os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
from transformers import AutoTokenizer
import multimolecule

SRC = "/root/autodl-tmp/rna_full.fasta"
OUT = "/root/autodl-tmp/rna_out/full/bp_maps"
MAPS = OUT + "/maps"
W, S, CAP = 500, 450, 50000
TH = 0.8
D = 128
NL = "\n"
WINDOWS_TOTAL = 84984

_IU = {}


def read_fasta(p):
    out = []
    name = None
    buf = []
    for line in io.open(p, encoding="utf-8"):
        line = line.strip()
        if line.startswith(">"):
            if name:
                out.append((name, "".join(buf)))
            name = line[1:].strip()
            buf = []
        elif line:
            buf.append(line)
    if name:
        out.append((name, "".join(buf)))
    return out


def windows(seq):
    L = len(seq)
    if L <= W:
        return [(0, seq)]
    if L > CAP:
        idx = [i * S for i in range(5)]
        idx += list(range(5 * S, L - W - 5 * S, CAP))
        idx += [L - W - i * S for i in range(5)]
        idx = sorted(set(i for i in idx if 0 <= i <= L - W))
    else:
        idx = list(range(0, L - W + 1, S))
        if idx[-1] != L - W:
            idx.append(L - W)
    return [(i, seq[i:i + W]) for i in idx]


def safe_key(key):
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", key).strip("_")
    if len(base) > 96:
        base = base[:96]
    return base + "_" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def triu_idx(L):
    iu = _IU.get(L)
    if iu is None:
        iu = np.triu_indices(L, 4)
        if len(_IU) < 64:
            _IU[L] = iu
    return iu


def block_edges(L):
    e = np.floor(np.linspace(0.0, float(L), D + 1)).astype(np.int64)
    np.clip(e, 0, L, out=e)
    e[0] = 0
    e[-1] = L
    return e


def downsample(cm):
    """Exact block mean of cm (LxL) into DxD; nearest-neighbour when L < D."""
    L = cm.shape[0]
    f = np.ascontiguousarray(cm, dtype=np.float64)
    S = np.zeros((L + 1, L + 1), dtype=np.float64)
    S[1:, 1:] = f.cumsum(axis=0).cumsum(axis=1)
    e = block_edges(L)
    s = e[:-1]
    t = np.maximum(e[1:], s + 1)
    area = S[np.ix_(t, t)] - S[np.ix_(s, t)] - S[np.ix_(t, s)] + S[np.ix_(s, s)]
    w = (t - s).astype(np.float64)
    return (area / np.outer(w, w)).astype(np.float16)


def window_stats(cm, L):
    """Stats over the upper triangle with |i-j| >= 4 (same region as pair extraction)."""
    iu = triu_idx(L)
    cmq = cm[iu]
    if cmq.size == 0:
        return 0, 0, 0.0, 0.0, 0.0, 0
    cm_mean = float(cmq.mean())
    cm_p90 = float(np.percentile(cmq, 90))
    cm_max = float(cmq.max())
    hot = cmq >= TH
    n_raw = int(hot.sum())
    ys = iu[0][hot]
    xs = iu[1][hot]
    vals = cmq[hot]
    n_pairs = 0
    if n_raw:
        order = np.lexsort((-xs, -ys, -vals))  # p desc, then a desc, b desc (match bp_full.py)
        used = np.zeros(L, dtype=bool)
        for k in order:
            a = ys[k]
            b = xs[k]
            if used[a] or used[b]:
                continue
            used[a] = True
            used[b] = True
            n_pairs += 1
    return n_pairs, n_raw, cm_mean, cm_p90, cm_max, int(cmq.size)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--vram-frac", type=float, default=0.10)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    os.makedirs(MAPS, exist_ok=True)
    DONE = OUT + "/maps_done.txt"
    IDX = OUT + "/maps_index.jsonl"

    done = set()
    if os.path.exists(DONE):
        for l in io.open(DONE, encoding="utf-8"):
            l = l.strip()
            if l:
                done.add(l)
    idx_ok = 0
    if os.path.exists(IDX):
        for l in io.open(IDX, encoding="utf-8"):
            try:
                done.add(json.loads(l)["key"])
                idx_ok += 1
            except Exception:
                pass
    seqs = read_fasta(SRC)
    allkeys = []
    jobs = []
    for name, seq in seqs:
        for i, w in windows(seq):
            key = name + "#" + str(i)
            allkeys.append(key)
            if key in done:
                continue
            jobs.append((key, name + "#w" + str(i) + "-" + str(i + len(w)), w))
    print("[maps] seqs=%d windows_total=%d done=%d todo=%d idx_lines=%d"
          % (len(seqs), len(allkeys), len(allkeys) - len(jobs), len(jobs), idx_ok), flush=True)
    if len(allkeys) != WINDOWS_TOTAL:
        print("[maps] WARN windows_total != %d (bp_full reference)" % WINDOWS_TOTAL, flush=True)
    if a.dry_run:
        dup = len(allkeys) - len(set(allkeys))
        print("[maps] dry-run: dup_keys=%d sample=%s" % (dup, jobs[0] if jobs else None), flush=True)
        return
    if a.limit:
        jobs = jobs[:a.limit]
    if not jobs:
        print("BP_MAPS_ALL_DONE", flush=True)
        return

    MP = glob.glob("/root/autodl-tmp/hf_cache/hub/models--multimolecule--bpfold/snapshots/*")[0]
    tok = AutoTokenizer.from_pretrained(MP)
    if a.vram_frac > 0:
        torch.cuda.set_per_process_memory_fraction(a.vram_frac)
    model = multimolecule.AutoModel.from_pretrained(MP).cuda().eval()
    print("[load] %s vram=%.2fGB cap=%.2f" % (MP, torch.cuda.memory_allocated() / 1e9,
                                              torch.cuda.get_device_properties(0).total_memory * a.vram_frac / 1e9), flush=True)

    B = a.batch
    i = 0
    n = 0
    nbytes = 0
    next_mark = 500
    t0 = time.time()
    with io.open(IDX, "a", encoding="utf-8") as jf, io.open(DONE, "a", encoding="utf-8") as df:
        while i < len(jobs):
            chunk = jobs[i:i + B]
            try:
                inputs = tok([w.replace("U", "T") for _, _, w in chunk], return_tensors="pt",
                             padding=True, truncation=True, max_length=512).to("cuda")
                with torch.no_grad():
                    o = model(**inputs)
                cm_all = o.contact_map.float().cpu().numpy()
            except torch.cuda.OutOfMemoryError:
                torch.cuda.empty_cache()
                if B <= 1:
                    raise
                B = max(1, B // 2)
                print("[maps] OOM -> batch=%d" % B, flush=True)
                continue

            for j, (key, win, w) in enumerate(chunk):
                L = len(w)
                base = cm_all[j][:L, :L]
                cm = np.maximum(base, base.T)
                n_pairs, n_raw, cm_mean, cm_p90, cm_max, _ = window_stats(cm, L)
                ds = downsample(cm)
                sk = safe_key(key)
                rel = "maps/" + sk + ".npz"
                dst = OUT + "/" + rel
                tmp = dst + ".tmp.npz"
                np.savez_compressed(tmp, **{"cm_ds": ds, "n_pairs_at_0.8": np.int64(n_pairs),
                                            "n_pairs_raw": np.int64(n_raw)})
                os.replace(tmp, dst)
                nbytes += os.path.getsize(dst)
                jf.write(json.dumps({
                    "key": key, "win": win, "len": L, "n_pairs": n_pairs,
                    "cm_mean": round(cm_mean, 5), "cm_p90": round(cm_p90, 5),
                    "cm_max": round(cm_max, 5), "ds_path": rel}) + NL)
                df.write(key + NL)
            jf.flush()
            df.flush()
            del cm_all, o, inputs
            i += len(chunk)
            n += len(chunk)
            if n >= next_mark:
                el = time.time() - t0
                rate = n / max(el, 1e-6)
                eta = (len(jobs) - n) / max(rate, 1e-6) / 3600.0
                print("[maps] %d/%d %.2f/s eta %.2fh vram %.2fGB npz %.1fMB batch=%d"
                      % (n, len(jobs), rate, eta, torch.cuda.max_memory_allocated() / 1e9,
                         nbytes / 1e6, B), flush=True)
                next_mark = (n // 500 + 1) * 500
    print("[maps] done n=%d in %.0fs" % (n, time.time() - t0), flush=True)
    print("BP_MAPS_ALL_DONE", flush=True)


if __name__ == "__main__":
    main()
