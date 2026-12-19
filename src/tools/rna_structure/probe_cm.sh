export PATH=/root/miniconda3/bin:$PATH
/root/miniconda3/bin/python - <<'PYS'
import os, glob, numpy as np, torch
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
from transformers import AutoTokenizer
import multimolecule
MP = glob.glob("/root/autodl-tmp/hf_cache/hub/models--multimolecule--bpfold/snapshots/*")[0]
print(open(os.path.join(MP, "README.md")).read()[:1500])
tok = AutoTokenizer.from_pretrained(MP)
model = multimolecule.AutoModel.from_pretrained(MP).cuda().eval()
seq = open("/root/autodl-tmp/rna_out/rnafold/PSTVd_full.fa").read().split("\n")[1].replace("U","T")
inputs = tok(seq, return_tensors="pt").to("cuda")
print("input_ids shape:", tuple(inputs["input_ids"].shape), "| first tokens:", inputs["input_ids"][0][:5].tolist())
with torch.no_grad():
    out = model(**inputs)
cm = out.contact_map[0].float().cpu().numpy()
print("cm shape:", cm.shape, "| min/max/mean:", round(float(cm.min()),3), round(float(cm.max()),3), round(float(cm.mean()),3))
print("quantiles:", [round(float(np.quantile(cm,q)),3) for q in (0.5,0.9,0.99)])
PYS
