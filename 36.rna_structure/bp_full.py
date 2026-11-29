# -*- coding: utf-8 -*-
"""BPfold windowed prediction over the full reference library."""
import io, json, os, glob, time
import numpy as np, torch
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
from transformers import AutoTokenizer
import multimolecule

SRC = "/root/autodl-tmp/rna_full.fasta"
OUT = "/root/autodl-tmp/rna_out/full/bp"
W, S, CAP = 500, 450, 50000
TH = 0.8
NL = chr(10)

def read_fasta(p):
    out = []; name = None; buf = []
    for line in io.open(p, encoding="utf-8"):
        line = line.strip()
        if line.startswith(">"):
            if name: out.append((name, "".join(buf)))
            name = line[1:].strip(); buf = []
        elif line:
            buf.append(line)
    if name: out.append((name, "".join(buf)))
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

def main():
    os.makedirs(OUT, exist_ok=True)
    DONE = OUT + "/done_windows.txt"
    JSONL = OUT + "/bpfold_full.jsonl"
    done = set(l.strip() for l in io.open(DONE, encoding="utf-8")) if os.path.exists(DONE) else set()
    seqs = read_fasta(SRC)
    jobs = []
    for name, seq in seqs:
        for i, w in windows(seq):
            key = name + "#" + str(i)
            if key in done:
                continue
            jobs.append((key, name + "#w" + str(i) + "-" + str(i + len(w)), w))
    print("seqs=" + str(len(seqs)) + " windows_todo=" + str(len(jobs)), flush=True)
    if not jobs:
        print("BP_ALL_DONE", flush=True)
        return
    MP = glob.glob("/root/autodl-tmp/hf_cache/hub/models--multimolecule--bpfold/snapshots/*")[0]
    tok = AutoTokenizer.from_pretrained(MP)
    model = multimolecule.AutoModel.from_pretrained(MP).cuda().eval()
    print("[load] ok", flush=True)
    t0 = time.time()
    n = 0
    B = 32
    with io.open(JSONL, "a", encoding="utf-8") as jf, io.open(DONE, "a", encoding="utf-8") as df:
        for i in range(0, len(jobs), B):
            chunk = jobs[i:i + B]
            inputs = tok([w.replace("U", "T") for _, _, w in chunk], return_tensors="pt",
                         padding=True, truncation=True, max_length=512).to("cuda")
            with torch.no_grad():
                o = model(**inputs)
            cm_all = o.contact_map.float().cpu().numpy()
            for j, (key, name, w) in enumerate(chunk):
                L = len(w)
                base = cm_all[j][:L, :L]
                cm = np.maximum(base, base.T)
                cand = []
                for a in range(L - 3):
                    for b in range(a + 4, L):
                        v = float(cm[a, b])
                        if v >= TH:
                            cand.append((v, a, b))
                cand.sort(reverse=True)
                used = set()
                pairs = []
                for v, a, b in cand:
                    if a in used or b in used:
                        continue
                    used.add(a)
                    used.add(b)
                    pairs.append([a, b, round(v, 3)])
                jf.write(json.dumps({"win": name, "len": L, "n_pairs": len(pairs),
                                     "pairs": pairs[:250]}) + NL)
                df.write(key + NL)
            jf.flush()
            df.flush()
            n += len(chunk)
            if (i // B) % 10 == 0:
                el = time.time() - t0
                rate = n / max(el, 1e-6)
                eta = (len(jobs) - n) / max(rate, 1e-6) / 3600
                print("[bp] %d/%d %.2f/s eta %.2fh vram %.2fGB" % (n, len(jobs), rate, eta,
                      torch.cuda.max_memory_allocated() / 1e9), flush=True)
    print("BP_ALL_DONE", flush=True)

if __name__ == "__main__":
    main()
