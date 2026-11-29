import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
export PATH=/root/miniconda3/bin:$PATH
export HF_HOME=/root/autodl-tmp/hf_cache
export HF_ENDPOINT=https://hf-mirror.com
echo "== python =="; python -V; which python
echo "== conda envs =="; conda env list 2>/dev/null | head
echo "== pyrosetta =="; python -c "import pyrosetta,sys;print('pyrosetta OK',pyrosetta.__file__)" 2>&1 | tail -3
echo "== torch =="; python -c "import torch;print(torch.__version__,torch.version.cuda,torch.cuda.is_available())"
echo "== gpu =="; nvidia-smi --query-gpu=memory.free,memory.used,memory.total --format=csv,noheader
echo "== procs =="; nvidia-smi --query-compute-apps=pid,used_memory,process_name --format=csv,noheader
echo "== disk =="; df -h /root/autodl-tmp | tail -1
echo "== nets =="; curl -sS -m 10 -o /dev/null -w "github:%{http_code}\n" https://github.com; curl -sS -m 10 -o /dev/null -w "zenodo:%{http_code}\n" https://zenodo.org; curl -sS -m 10 -o /dev/null -w "hfmirror:%{http_code}\n" https://hf-mirror.com
echo "== dirs =="; ls /root/autodl-tmp/rna_out/ 2>/dev/null; ls /root/autodl-tmp/rna_out/rnafold/ 2>/dev/null | head
echo "== fasta =="; head -3 /root/autodl-tmp/rna_out/rnafold/PSTVd_full.fa; wc -c /root/autodl-tmp/rna_out/rnafold/PSTVd_full.fa
echo "== existing zfold/structRFM =="; find /root/autodl-tmp -maxdepth 3 -iname "*zfold*" -o -maxdepth 3 -iname "*structRFM*" 2>/dev/null | head
echo "== pip list rel =="; pip list 2>/dev/null | grep -Ei "biopython|numpy|pandas|tqdm|transformers|huggingface|einops|omegaconf|hydra|pyrosetta|structRFM|BPfold" 
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=180)
print(stdout.read().decode(errors="replace"))
print("STDERR:", stderr.read().decode(errors="replace")[-2000:])
c.close()
