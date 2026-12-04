export PATH=/root/miniconda3/bin:$PATH
/root/miniconda3/bin/python - <<'PYS'
import os, glob, numpy as np, torch, re
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
from transformers import AutoTokenizer
import multimolecule
MP = glob.glob("/root/autodl-tmp/hf_cache/hub/models--multimolecule--bpfold/snapshots/*")[0]
tok = AutoTokenizer.from_pretrained(MP)
model = multimolecule.AutoModel.from_pretrained(MP).cuda().eval()
def rfold_pairs(dbn_line, L):
    m = re.match(r"^([.()\[\]{}<>]+)", dbn_line.strip())
    if not m: return set()
    stack=[]; s=set()
    for i,ch in enumerate(m.group(1)):
        if ch=="(": stack.append(i)
        elif ch==")" and stack: s.add((stack.pop(), i))
    return s
for fa in ("PSTVd_full.fa", "TMV_3end300.fa"):
    lines = open(f"/root/autodl-tmp/rna_out/rnafold/{fa}").read().splitlines()
    seq = lines[1].replace("U","T"); L=len(seq)
    rf = rfold_pairs(lines[2], L) if len(lines)>2 else set()
    inputs = tok(seq, return_tensors="pt").to("cuda")
    with torch.no_grad(): out = model(**inputs)
    cm = out.contact_map[0].float().cpu().numpy(); cm = np.maximum(cm[:L,:L], cm[:L,:L].T)
    print(f"\n{fa} L={L} | RNAfold {len(rf)} 对")
    for th in (0.6, 0.7, 0.75, 0.8, 0.85, 0.9):
        cand = [(float(cm[i,j]), i, j) for i in range(L-3) for j in range(i+4, L) if cm[i,j] >= th]
        cand.sort(reverse=True)
        used=set(); pairs=set()
        for p,i,j in cand:
            if i in used or j in used: continue
            used.add(i); used.add(j); pairs.add((i,j))
        both = len(pairs & rf)
        prec = both/max(len(pairs),1); rec = both/max(len(rf),1)
        print(f"  th={th}: {len(pairs):3} 对 | 与RNAfold一致 {both:3} | prec {prec:.2f} rec {rec:.2f}")
PYS
