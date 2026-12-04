#!/usr/bin/env bash
# Full-library RNA structure run: RNAfold (CPU, full length) + structRFM embeddings (GPU)
# BPfold windowed run is launched separately (run_bp_full.sh) to avoid resource contention.
set -u
export PATH=/root/miniconda3/bin:$PATH
export HF_HOME=/root/autodl-tmp/hf_cache
export HF_ENDPOINT=https://hf-mirror.com
PY=/root/miniconda3/bin/python
mkdir -p /root/autodl-tmp/rna_out/full

echo "=== [1/2] RNAfold full-length (8,787) ==="
$PY - <<'PYS'
import io, os, subprocess, re, json
src = "/root/autodl-tmp/rna_full.fasta"
outdir = "/root/autodl-tmp/rna_out/full"
os.makedirs(outdir, exist_ok=True)
recs = []
if os.path.exists(f"{outdir}/rnafold_full.json"):
    recs = json.load(io.open(f"{outdir}/rnafold_full.json"))
    print("resume: already", len(recs))
done = {r["name"] for r in recs}
blocks = [b for b in io.open(src, encoding="utf-8").read().split(">")[1:] if b.strip()]
todo = []
for b in blocks:
    lines = b.strip().splitlines()
    if not lines: continue
    name = lines[0].strip()
    if name in done: continue
    seq = "".join(lines[1:]).replace("U", "T")
    todo.append((name, seq))
print("todo:", len(todo), "of", len(blocks))
# RNAfold 对超长序列很慢：>20kb 只折首尾各 5kb（记录 truncated 标记）
BATCH = 40
for i in range(0, len(todo), BATCH):
    chunk = todo[i:i+BATCH]
    pool = f"{outdir}/pool_{i}.fa"
    with io.open(pool, "w", encoding="utf-8") as f:
        for name, seq in chunk:
            note = ""
            if len(seq) > 20000:
                seq = seq[:5000] + "N"*20 + seq[-5000:]
                note = "truncated_to_10kb_ends"
            f.write(f">{name}||{note}\n{seq}\n")
    r = subprocess.run(["RNAfold", "--noPS", "--noLP", "-i", pool], capture_output=True, text=True)
    lines = r.stdout.splitlines()
    j = 0
    while j < len(lines):
        if lines[j].startswith(">"):
            hdr = lines[j][1:].strip()
            name, _, note = hdr.partition("||")
            seq = lines[j+1].strip() if j+1 < len(lines) else ""
            dl = lines[j+2].strip() if j+2 < len(lines) else ""
            m = re.match(r"^([.()\[\]{}<>]+)\s+\(\s*(-?\d+\.\d+)\s*\)\s*$", dl)
            if m:
                recs.append({"name": name, "len": len(seq), "mfe": float(m.group(2)),
                             "dbn": m.group(1), "note": note})
            j += 3
        else:
            j += 1
    os.remove(pool)
    json.dump(recs, io.open(f"{outdir}/rnafold_full.json", "w"))
    if (i // BATCH) % 10 == 0:
        print(f"[rnafold] {len(recs)}/{len(blocks)}", flush=True)
print("RNAFOLD_DONE", len(recs))
PYS

echo "=== [2/2] structRFM embeddings full-length (truncate 512) ==="
$PY - <<'PYS'
import io, os, json, time
import numpy as np, torch
import os
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
from transformers import AutoModel, AutoTokenizer
src = "/root/autodl-tmp/rna_full.fasta"
outdir = "/root/autodl-tmp/rna_out/full"
os.makedirs(outdir, exist_ok=True)
DONE = f"{outdir}/srfm_done.txt"; JSONL = f"{outdir}/srfm_embeddings.jsonl"
done = set(l.strip() for l in io.open(DONE, encoding="utf-8")) if os.path.exists(DONE) else set()
blocks = [b for b in io.open(src, encoding="utf-8").read().split(">")[1:] if b.strip()]
todo = []
for b in blocks:
    lines = b.strip().splitlines()
    if not lines: continue
    name = lines[0].strip()
    if name in done: continue
    seq = "".join(lines[1:]).replace("T", "U")
    todo.append((name, seq[:512]))
print("srfm todo:", len(todo))
if todo:
    tok = AutoTokenizer.from_pretrained("heqin-zhu/structRFM")
    model = AutoModel.from_pretrained("heqin-zhu/structRFM").cuda().eval()
    t0 = time.time()
    with io.open(JSONL, "a", encoding="utf-8") as jf, io.open(DONE, "a", encoding="utf-8") as df:
        B = 32
        for i in range(0, len(todo), B):
            chunk = todo[i:i+B]
            inputs = tok([s for _, s in chunk], return_tensors="pt", padding=True,
                         truncation=True, max_length=512).to("cuda")
            with torch.no_grad():
                o = model(**inputs)
            h = o.last_hidden_state.float()
            m = inputs["attention_mask"].unsqueeze(-1).float()
            cls = h[:, 0, :].cpu().numpy()
            mean = ((h*m).sum(1)/m.sum(1).clamp(min=1)).cpu().numpy()
            for j, (name, _) in enumerate(chunk):
                jf.write(json.dumps({"name": name,
                                     "cls": [round(float(x),5) for x in cls[j]],
                                     "mean": [round(float(x),5) for x in mean[j]]})+"\n")
                df.write(name+"\n")
            jf.flush(); df.flush()
            if (i//B) % 20 == 0:
                el=time.time()-t0; n=i+len(chunk)
                print(f"[srfm] {n}/{len(todo)} {n/max(el,1e-6):.0f}/s", flush=True)
print("SRFM_DONE")
PYS
echo "ALL_DONE"
