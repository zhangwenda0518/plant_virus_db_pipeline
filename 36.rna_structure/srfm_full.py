# -*- coding: utf-8 -*-
"""structRFM embeddings over 8,787 full-length records (truncated to 512). Resumable."""
import io, json, os, time
import numpy as np, torch
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
from transformers import AutoModel, AutoTokenizer
NL = chr(10)
SRC = "/root/autodl-tmp/rna_full.fasta"
OUT = "/root/autodl-tmp/rna_out/full"

def main():
    os.makedirs(OUT, exist_ok=True)
    DONE = OUT + "/srfm_done.txt"
    JSONL = OUT + "/srfm_embeddings.jsonl"
    done = set(l.strip() for l in io.open(DONE, encoding="utf-8")) if os.path.exists(DONE) else set()
    blocks = [b for b in io.open(SRC, encoding="utf-8").read().split(">")[1:] if b.strip()]
    todo = []
    for b in blocks:
        ls = b.strip().splitlines()
        if not ls:
            continue
        name = ls[0].strip()
        if name in done:
            continue
        todo.append((name, "".join(ls[1:]).replace("T", "U")[:512]))
    print("srfm todo=%d of %d" % (len(todo), len(blocks)), flush=True)
    if not todo:
        print("SRFM_DONE", flush=True)
        return
    tok = AutoTokenizer.from_pretrained("heqin-zhu/structRFM")
    model = AutoModel.from_pretrained("heqin-zhu/structRFM").cuda().eval()
    t0 = time.time()
    B = 32
    with io.open(JSONL, "a", encoding="utf-8") as jf, io.open(DONE, "a", encoding="utf-8") as df:
        for i in range(0, len(todo), B):
            chunk = todo[i:i + B]
            inp = tok([s for _, s in chunk], return_tensors="pt", padding=True,
                      truncation=True, max_length=512).to("cuda")
            with torch.no_grad():
                o = model(**inp)
            h = o.last_hidden_state.float()
            m = inp["attention_mask"].unsqueeze(-1).float()
            cls = h[:, 0, :].cpu().numpy()
            mean = ((h * m).sum(1) / m.sum(1).clamp(min=1)).cpu().numpy()
            for j, (name, _) in enumerate(chunk):
                jf.write(json.dumps({"name": name,
                                     "cls": [round(float(x), 5) for x in cls[j]],
                                     "mean": [round(float(x), 5) for x in mean[j]]}) + NL)
                df.write(name + NL)
            jf.flush()
            df.flush()
            if (i // B) % 20 == 0:
                el = time.time() - t0
                n = i + len(chunk)
                print("[srfm] %d/%d %.0f/s" % (n, len(todo), n / max(el, 1e-6)), flush=True)
    print("SRFM_DONE", flush=True)

if __name__ == "__main__":
    main()
