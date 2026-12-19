export PATH=/root/miniconda3/bin:$PATH
/root/miniconda3/bin/python - <<'PYS'
import os, glob, numpy as np, torch
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
from transformers import AutoTokenizer
import multimolecule
from BPfold.util.postprocess import apply_constraints
MP = glob.glob("/root/autodl-tmp/hf_cache/hub/models--multimolecule--bpfold/snapshots/*")[0]
tok = AutoTokenizer.from_pretrained(MP)
model = multimolecule.AutoModel.from_pretrained(MP).cuda().eval()
def onehot(seq):
    # A,C,G,U 4 列 one-hot（BPfold constraint_matrix_batch 期望的 x）
    idx = {"A":0,"C":1,"G":2,"U":3,"T":3,"N":4}
    arr = np.zeros((len(seq), 4), dtype=np.float32)
    for i,ch in enumerate(seq.upper()):
        j = idx.get(ch, 4)
        if j < 4: arr[i,j] = 1.0
        else: arr[i,:] = 0.25
    return arr
for fa in ("PSTVd_full.fa", "TMV_3end300.fa"):
    p = f"/root/autodl-tmp/rna_out/rnafold/{fa}"
    lines = open(p).read().splitlines(); name = lines[0][1:]; seq = lines[1].replace("U","T")
    inputs = tok(seq, return_tensors="pt").to("cuda")
    with torch.no_grad(): out = model(**inputs)
    cm = out.contact_map[0].float().cpu().numpy()
    L = len(seq); cm = np.maximum(cm[:L,:L], cm[:L,:L].T)
    x = torch.from_numpy(onehot(seq)).unsqueeze(0)          # [1,L,4]
    eps = 1e-6
    cm_c = np.clip(cm, eps, 1-eps)
    logit = np.log(cm_c/(1-cm_c))
    u = torch.from_numpy(logit.astype(np.float32)).unsqueeze(0)  # [1,L,L] logits
    pred = apply_constraints(u, x, 0.01, 0.1, 100, 1.6, True, 1.5)
    post = (pred > 0.5).float()[0].numpy()
    npairs = int((post.sum())//2)
    # 与 RNAfold 对照
    rf = None
    dbn_line = lines[2] if len(lines)>2 else ""
    import re
    m = re.match(r"^([.()\[\]{}<>]+)\s+\(\s*(-?\d+\.\d+)\s*\)", dbn_line)
    if m:
        stack=[]; rfp=set()
        for i,ch in enumerate(m.group(1)):
            if ch=="(": stack.append(i)
            elif ch==")" and stack: rfp.add((stack.pop(), i))
        both = sum(1 for i in range(L) for j in range(i+1,L) if post[i,j]>0 and (i,j) in rfp)
        rf = (len(rfp), both)
    print(f"{name:20} len={L} | postprocess pairs={npairs} | RNAfold={rf[0] if rf else '?'} 一致={rf[1] if rf else '?'}")
PYS
