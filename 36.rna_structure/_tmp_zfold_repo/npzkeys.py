import paramiko
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("connect.nmb2.seetacloud.com", port=21785, username="root", password="wP6uFyoYc+Vn", timeout=25)
cmd = r'''
cd /root/autodl-tmp/zfold_pstvd
/root/miniconda3/bin/python - <<'PY'
import numpy as np
d=np.load('run/PSTVd_full.npz',allow_pickle=True)
dist=d['distance'].item()
print('keys',list(dist.keys()))
for k,v in dist.items():
    print(k, np.asarray(v).shape, np.asarray(v).dtype)
print('contact', d['contact'].shape, float(d['contact'].min()), float(d['contact'].max()))
PY
echo "== fold status =="; ps -o pid,etime,time,pcpu -p 78599,120855,121665 2>/dev/null; ls -la run/*.pdb 2>/dev/null
'''
stdin, stdout, stderr = c.exec_command(cmd, timeout=40)
print(stdout.read().decode(errors="replace"))
c.close()
