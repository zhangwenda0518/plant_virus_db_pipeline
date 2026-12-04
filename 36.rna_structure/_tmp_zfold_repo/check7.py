import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
echo "== predict end =="; grep -av "OpenBLAS\|pthread_create\|address space\|RLIMIT\|Loading weights" /root/autodl-tmp/zfold_pstvd/run/predict.log | tail -18
echo "== npz =="; ls -la /root/autodl-tmp/zfold_pstvd/run/PSTVd_full.npz
/root/miniconda3/bin/python -c "import numpy as np;d=np.load('/root/autodl-tmp/zfold_pstvd/run/PSTVd_full.npz',allow_pickle=True);print(list(d.keys()));print({k:(v.shape if hasattr(v,'shape') else type(v)) for k,v in d.items()})"
echo "== fold =="; tail -20 /root/autodl-tmp/zfold_pstvd/run/fold.log 2>/dev/null; ps aux | grep "[f]old.py" | head -2
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=45)
print(stdout.read().decode(errors="replace"))
c.close()
