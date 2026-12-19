# -*- coding: utf-8 -*-
"""structRFM embedding extraction over the RNA terminal-window library.

Extracts per-sequence representations (CLS + mean-pooled) with structRFM
(structure-guided RNA foundation model, Nature 2026). These embeddings support
zero-shot structural clustering / nearest-neighbour retrieval — the model's
published strength. NOTE: structRFM pairwise matrices are NOT base-pair
probabilities; do not use them as secondary-structure predictions (verified
0% overlap with RNAfold on PSTVd, 2026-11-16).

Resumable: skips names in done_names.txt, appends to embeddings.jsonl.
"""
import io, json, os, sys, time
import numpy as np
import torch

os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
from transformers import AutoModel, AutoTokenizer

FASTA = "/root/autodl-tmp/rna_batch.fasta"
OUT = "/root/autodl-tmp/rna_out/srfm_embed"
os.makedirs(OUT, exist_ok=True)
DONE = os.path.join(OUT, "done_names.txt")
JSONL = os.path.join(OUT, "embeddings.jsonl")
BATCH = 32

def read_fasta(path):
    out = []
    with io.open(path, encoding="utf-8") as f:
        name, buf = None, []
        for line in f:
            line = line.strip()
            if line.startswith(">"):
                if name: out.append((name, "".join(buf)))
                name, buf = line[1:].strip(), []
            elif line:
                buf.append(line)
        if name: out.append((name, "".join(buf)))
    return out

def main():
    seqs = read_fasta(FASTA)
    done = set()
    if os.path.exists(DONE):
        done = {l.strip() for l in io.open(DONE, encoding="utf-8") if l.strip()}
    todo = [(n, s.replace("T", "U")) for n, s in seqs if n not in done]
    print(f"total={len(seqs)} done={len(done)} todo={len(todo)}", flush=True)
    if not todo:
        print("ALL_DONE", flush=True); return
    print("[load] tokenizer+model", flush=True)
    tok = AutoTokenizer.from_pretrained("heqin-zhu/structRFM")
    model = AutoModel.from_pretrained("heqin-zhu/structRFM").cuda().eval()
    print("[load] ok", flush=True)
    t0 = time.time(); n_new = 0
    with io.open(JSONL, "a", encoding="utf-8") as jf, io.open(DONE, "a", encoding="utf-8") as df:
        for i in range(0, len(todo), BATCH):
            chunk = todo[i:i + BATCH]
            names = [n for n, _ in chunk]
            seq_batch = [s for _, s in chunk]
            inputs = tok(seq_batch, return_tensors="pt", padding=True, truncation=True, max_length=512).to("cuda")
            with torch.no_grad():
                out = model(**inputs)
            h = out.last_hidden_state.float()                      # [B, T, 768]
            mask = inputs["attention_mask"].unsqueeze(-1).float()   # [B, T, 1]
            cls = h[:, 0, :].cpu().numpy()
            mean = ((h * mask).sum(1) / mask.sum(1).clamp(min=1)).cpu().numpy()
            for j, name in enumerate(names):
                rec = {"name": name,
                       "cls": [round(float(x), 5) for x in cls[j]],
                       "mean": [round(float(x), 5) for x in mean[j]]}
                jf.write(json.dumps(rec) + "\n")
                df.write(name + "\n")
            jf.flush(); df.flush()
            n_new += len(names)
            if n_new % 320 == 0 or i + BATCH >= len(todo):
                el = time.time() - t0
                rate = n_new / max(el, 1e-6)
                eta = (len(todo) - n_new) / max(rate, 1e-6) / 60
                print(f"[progress] {n_new}/{len(todo)} {rate:.1f} seq/s eta {eta:.1f}min "
                      f"vram {torch.cuda.max_memory_allocated()/1e9:.2f}GB", flush=True)
    print("ALL_DONE", flush=True)

if __name__ == "__main__":
    main()
