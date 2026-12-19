export PATH=/root/miniconda3/bin:$PATH
/root/miniconda3/bin/python - <<'PYS'
import os, glob, numpy as np, torch, inspect
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
from transformers import AutoTokenizer
import multimolecule
import BPfold.util.postprocess as pp
print("apply_constraints sig:", inspect.signature(pp.apply_constraints))
MP = glob.glob("/root/autodl-tmp/hf_cache/hub/models--multimolecule--bpfold/snapshots/*")[0]
tok = AutoTokenizer.from_pretrained(MP)
model = multimolecule.AutoModel.from_pretrained(MP).cuda().eval()
seq = open("/root/autodl-tmp/rna_out/rnafold/PSTVd_full.fa").read().split("\n")[1].replace("U","T")
inputs = tok(seq, return_tensors="pt").to("cuda")
with torch.no_grad():
    out = model(**inputs)
cm = out.contact_map[0].float().cpu().numpy()
L = len(seq)
cm = cm[:L,:L]; cm = np.maximum(cm, cm.T)
# one-hot: A,C,G,U,N -> 5? BPfold seq_onehot 维度看源码
import re
src = inspect.getsource(pp.apply_constraints)
print("apply_constraints head:", src[:900].replace("\n"," ")[:600])
PYS
